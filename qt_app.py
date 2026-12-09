"""Qt desktop entry point for the integrated process console."""

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QKeySequence, QPixmap, QShortcut, QTextCharFormat, QTextCursor, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QHBoxLayout, QLabel,
    QDialog, QFileDialog, QInputDialog, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from legacy.tk_app import (
    FA_ICON_DIR, ManagedProcess, PlatformRuntime,
    ProcessGroup, ProcessManager, WindowController, _text, ansi_segments, is_workflow_command,
    parse_process_groups, process_config_data, resolve_config_path, scan_lsl_streams, user_config_path, validate_macro_cycles,
)
APP_DIR = Path(__file__).resolve().parent


def resource_path(relative):
    """Resolve assets from source checkout or PyInstaller bundle."""
    return Path(getattr(sys, "_MEIPASS", APP_DIR)) / relative


BUNDLED_CONFIG_PATH = resource_path("processes.json")


def install_app_font():
    """Register the bundled CJK font before any widgets are created."""
    app = QApplication.instance()
    if app.property("cjkFontReady"):
        return
    family = "Noto Sans CJK SC"
    font_path = resource_path("assets/fonts/NotoSansCJKsc-Regular.otf")
    font_id = QFontDatabase.addApplicationFont(str(font_path))
    if font_id < 0 or family not in QFontDatabase.applicationFontFamilies(font_id):
        raise OSError(f"Cannot load {family}: {font_path}")
    font = app.font()
    font.setFamilies([family])
    app.setFont(font)
    app.setProperty("cjkFontReady", True)


from qt_dialogs import ProcessEditor
from version import VERSION_STRING


STYLE = """
QMainWindow, QWidget#workspace { background: #f4f7fb; color: #243954; }
QLabel#title { font-size: 18pt; font-weight: 600; }
QLabel#root, QLabel#version, QLabel#status { color: #566b86; }
QWidget#pane { background: white; border: 1px solid #d7e2ef; border-radius: 8px; }
QScrollArea#addActions, QScrollArea#addActions QWidget { border: 0; background: transparent; }
QScrollArea#addActions QPushButton { background: transparent; border: 0; padding: 4px 8px; }
QScrollArea#addActions QPushButton:hover { background: #eaf1f8; }
QLabel[section="true"] { font-weight: 600; }
QTreeWidget, QPlainTextEdit { background: white; border: 1px solid #d7e2ef;
    border-radius: 6px; color: #243954; selection-background-color: #dcecff;
    selection-color: #143f6d; }
QTreeWidget::item { min-height: 30px; }
QHeaderView::section { background: #eef4fb; color: #435974; border: 0;
    border-bottom: 1px solid #d7e2ef; padding: 8px 6px; }
QPushButton { background: #eaf1f8; color: #243954; border: 1px solid #d7e2ef;
    border-radius: 6px; padding: 6px 12px; }
QPushButton:hover { background: #dcecff; }
QPushButton:focus { border-color: #0b67d1; }
QPushButton:disabled { color: #69798b; background: #f4f7fb; }
QPushButton#primary:enabled { color: white; background: #0b72e7; border-color: #0b72e7; }
QPushButton#primary:hover { background: #075bbd; }
QScrollBar:vertical { width: 12px; background: #eaf1f8; border-radius: 6px; }
QScrollBar:horizontal { height: 12px; background: #eaf1f8; border-radius: 6px; }
QScrollBar::handle { background: #647894; border-radius: 6px; }
QScrollBar::handle:hover { background: #526985; }
QScrollBar::handle:vertical { min-height: 24px; }
QScrollBar::handle:horizontal { min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

DIALOG_STYLE = """
QCheckBox#languageSupport::indicator { width: 16px; height: 16px; }
QCheckBox#languageSupport::indicator:unchecked:enabled {
    background: white; border: 2px solid #526985; border-radius: 3px;
}
QCheckBox#languageSupport::indicator:unchecked:hover:enabled { border-color: #0b67d1; }
QDialog { background-color: #f4f7fb; color: #243954; }
QDialog QLabel, QDialog QCheckBox { background: transparent; color: #243954; }
QDialog QLineEdit, QDialog QListWidget, QDialog QPlainTextEdit {
    background: white; color: #243954; border: 1px solid #d7e2ef; border-radius: 6px;
    padding: 4px; selection-background-color: #dcecff; selection-color: #143f6d;
}
QDialog QLineEdit:focus, QDialog QListWidget:focus, QDialog QPlainTextEdit:focus {
    border-color: #0b67d1;
}
"""


class ProcessTree(QTreeWidget):
    def __init__(self, console):
        super().__init__()
        self.console = console

    def wheelEvent(self, event: QWheelEvent):
        # Keep high-resolution trackpad deltas instead of converting them to rows.
        delta = event.pixelDelta().y()
        if delta and not event.modifiers():
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        row = self.itemAt(pos)
        if event.button() == Qt.MouseButton.LeftButton and row and self.columnAt(pos.x()) == 1:
            item = row.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(item, ManagedProcess):
                self.console._cycle_gui([item], item.gui_mode)
                return
        super().mousePressEvent(event)

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        row = self.itemAt(event.position().toPoint())
        source = self.currentItem()
        if source and row and source is not row:
            position = self.dropIndicatorPosition()
            self.console._move_row(source.data(0, Qt.ItemDataRole.UserRole),
                                   row.data(0, Qt.ItemDataRole.UserRole), position)
        event.ignore()


class PinnedWindow(QDialog):
    def __init__(self, console):
        super().__init__(console, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.console = console

    def closeEvent(self, event):
        self.console._unpin()
        event.accept()


class QtConsole(QMainWindow):
    def __init__(self, config_path: Path | None = None):
        install_app_font()
        super().__init__()
        self.lang = "zh"
        self.setWindowTitle(self.tr_key("app_title"))
        self.setWindowIcon(QIcon(str(resource_path("assets/integrated-term-icon.png"))))
        self.resize(1100, 680)
        self.setMinimumSize(700, 420)
        self.setStyleSheet(STYLE)
        self.config_path = config_path or user_config_path()
        path = self.config_path
        if config_path is None and not path.is_file():
            path = BUNDLED_CONFIG_PATH
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Expected a JSON configuration object")
        root = resolve_config_path(raw.get("root_dir", str(APP_DIR)), PlatformRuntime().target)
        self.root_dir = root
        groups = parse_process_groups(raw, root)
        validate_macro_cycles([item.spec for group in groups for item in group.items])
        self.manager = ProcessManager(root, self._manager_event, self.lang)
        self.manager.groups = groups
        self.window_controller = WindowController(None, warn=self._window_warning)
        self.rows = {}
        self.group_rows = {}
        self.pinned = self.terminal = None
        self.labels = []
        self._restart = None
        self._rendering_tree = False
        self._hold_started = None
        self._active_log = None
        self._log_snapshot = []
        self._log_dirty = False
        self._status_dirty = False
        self._build(root)
        self._populate()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)

    def tr_key(self, key, **values):
        return _text(self.lang, key, **values)

    def dialog_parent(self):
        return self

    def _window_warning(self, title, message):
        QMessageBox.warning(self, str(title), str(message))

    def _label(self, key):
        label = QLabel(self.tr_key(key))
        self.labels.append((label, key))
        return label

    def _button(self, key, command, icon=None):
        button = QPushButton(self.tr_key(key))
        if icon:
            self._icon(button, icon)
        button.clicked.connect(command)
        self.labels.append((button, key))
        return button

    @staticmethod
    def _icon(button, icon, variant="dark"):
        path = resource_path(f"assets/icons/fa/{icon}-{variant}-36.png")
        if not path.is_file():
            path = FA_ICON_DIR / f"{icon}-{variant}-36.png"
        button.setIcon(QIcon(str(path)))

    def _build(self, root):
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(16, 12, 16, 12)
        header = QHBoxLayout()
        title = self._label("integrated")
        title.setObjectName("title")
        header.addWidget(title)
        header.addWidget(self._label("console"))
        header.addWidget(QLabel(self.manager.runtime.target))
        header.addStretch()
        self.language_button = self._button("language", self._toggle_language)
        self.export_button = self._button("export_config", self._export_config, "save")
        self.import_button = self._button("import_config", self._import_config, "import")
        self.root_button = self._button("set_root", self._choose_root, "folder")
        for button in (self.language_button, self.export_button, self.import_button):
            header.addWidget(button)
        header.addWidget(self.root_button)
        layout.addLayout(header)
        self.root_label = QLabel(str(root))
        self.root_label.setObjectName("root")
        self.root_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.root_label.setWordWrap(True)
        layout.addWidget(self.root_label)

        split = QSplitter()
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)
        processes, output = QWidget(), QWidget()
        split.addWidget(processes)
        split.addWidget(output)
        split.setSizes([525, 525])
        left, right = QVBoxLayout(processes), QVBoxLayout(output)
        self.process_panel = processes
        for panel, pane in ((processes, left), (output, right)):
            panel.setObjectName("pane")
            pane.setContentsMargins(10, 10, 10, 10)
        top, log_top = QHBoxLayout(), QHBoxLayout()
        for container, label in ((top, "process_list"), (log_top, "output")):
            heading = self._label(label)
            heading.setProperty("section", True)
            container.addWidget(heading)
            container.addStretch()
        self.add_actions = QScrollArea()
        self.add_actions.setObjectName("addActions")
        self.add_actions.setWidgetResizable(True)
        self.add_actions.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        buttons_widget = QWidget()
        buttons = QHBoxLayout(buttons_widget)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(6)
        buttons_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.workflow_button = self._button("add_workflow", lambda: self._add(workflow=True), "plus")
        self.add_button = self._button("add_process", self._add, "plus")
        self.group_button = self._button("new_group", self._add_group, "plus")
        for button in (self.workflow_button, self.add_button, self.group_button):
            buttons.addWidget(button)
        self.add_actions.setWidget(buttons_widget)
        self.add_actions.setMinimumWidth(100)
        self._resize_add_actions()
        top.addWidget(self.add_actions)
        self.pin_button = self._button("pin", self._pin, "pin")
        self.pin_button.setToolTip(self.tr_key("pin_hint"))
        top.addWidget(self.pin_button)
        left.addLayout(top)

        self.tree = ProcessTree(self)
        self._tree_headings()
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setStretchLastSection(False)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.currentItemChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(self._activate_row)
        self.tree.itemExpanded.connect(lambda row: self._expanded(row, True))
        self.tree.itemCollapsed.connect(lambda row: self._expanded(row, False))
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDropIndicatorShown(True)
        QShortcut(QKeySequence("Return"), self.tree, self._start_selected, context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Space"), self.tree, self._edit, context=Qt.ShortcutContext.WidgetShortcut)
        left.addWidget(self.tree, 1)
        actions = QHBoxLayout()
        self.start_button = QPushButton(self.tr_key("start"))
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self._toggle_processes)
        self._hold = QTimer(self, interval=25)
        self._hold.timeout.connect(self._update_hold)
        self.start_button.pressed.connect(self._press_start)
        self.start_button.released.connect(self._release_start)
        actions.addWidget(self.start_button)
        self.gui_button = QPushButton(self.tr_key("auto"))
        self._icon(self.gui_button, "monitor")
        self.gui_button.clicked.connect(self._toggle_gui)
        actions.addWidget(self.gui_button)
        self.terminal_button = self._button("terminal", self._toggle_terminal, "terminal")
        self.terminal_button.hide()
        actions.addWidget(self.terminal_button)
        actions.addStretch()
        self.remove_button = self._button("remove", self._remove, "trash")
        self.edit_button = self._button("edit", self._edit, "edit")
        actions.addWidget(self.remove_button)
        actions.addWidget(self.edit_button)
        left.addLayout(actions)

        self.log_status = QLabel()
        log_top.addWidget(self.log_status)
        right.addLayout(log_top)
        self.log = self._new_log()
        right.addWidget(self.log, 1)
        footer = QHBoxLayout()
        self.status = QLabel(self.tr_key("ready"))
        self.status.setObjectName("status")
        footer.addWidget(self.status, 1)
        self.version = QLabel(f"v{VERSION_STRING}")
        self.version.setObjectName("version")
        footer.addWidget(self.version)
        self.logo = QLabel()
        logo = QPixmap(str(resource_path("assets/active-intelligence-lockup.png")))
        ratio = self.devicePixelRatioF()
        logo = logo.scaledToWidth(round(logo.width() * ratio / 3), Qt.TransformationMode.SmoothTransformation)
        logo.setDevicePixelRatio(ratio)
        self.logo.setPixmap(logo)
        footer.addWidget(self.logo)
        layout.addLayout(footer)
        self._split, self._main_left = split, left
        self._quit_shortcut(self)

    def _quit_shortcut(self, window):
        key = QKeySequence("Ctrl+Q")
        QShortcut(key, window, self.close)

    def _resize_add_actions(self):
        buttons = self.add_actions.widget()
        buttons.layout().activate()
        size = buttons.sizeHint()
        buttons.setMinimumSize(size)
        self.add_actions.setMaximumWidth(size.width() + 1)
        self.add_actions.setFixedHeight(size.height() + 2)

    def _save_config(self):
        data = process_config_data(self.manager.root_dir, self.manager.groups)
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _toggle_language(self):
        self.lang = "en" if self.lang == "zh" else "zh"
        self.manager.lang = self.lang
        self._tree_headings()
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            group = parent.data(0, Qt.ItemDataRole.UserRole)
            parent.setText(0, group.localized_name(self.lang))
            for item in group.items:
                self.rows[id(item)].setText(0, item.spec.localized_name(self.lang))
        for widget, key in self.labels:
            widget.setText(self.tr_key(key))
        self.pin_button.setToolTip(self.tr_key("pin_hint"))
        self._refresh_status()

    def _choose_root(self):
        value = QFileDialog.getExistingDirectory(self, self.tr_key("set_root"), str(self.manager.root_dir))
        if value:
            self.manager.root_dir = Path(value)
            self.root_label.setText(value)
            self._save_config()

    def _import_config(self):
        value, _ = QFileDialog.getOpenFileName(self, self.tr_key("import_config"), "", "JSON (*.json)")
        if value:
            self.config_path = Path(value)
            self._save_config()

    def _export_config(self):
        value, _ = QFileDialog.getSaveFileName(self, self.tr_key("export_config"), "processes.json", "JSON (*.json)")
        if value:
            old = self.config_path
            self.config_path = Path(value)
            self._save_config()
            self.config_path = old

    def _choose_uv(self):
        return None

    def _add(self, workflow=False):
        dialog = ProcessEditor(self, workflow=workflow)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result:
            self.manager.add(dialog.result, self.manager.groups[0])
            self._save_config()
            self._refresh_tree()

    def _add_group(self):
        self.manager.add_group(self.tr_key("new_group"))
        self._save_config()
        self._refresh_tree()

    def _refresh_tree(self):
        selected = list(self._selected_processes())
        self.tree.clear(); self.rows.clear(); self._populate()
        for item in selected:
            if id(item) in self.rows:
                self.tree.setCurrentItem(self.rows[id(item)])

    def _expanded(self, row, expanded):
        if self._rendering_tree:
            return
        group = row.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(group, ProcessGroup):
            group.expanded = expanded
            self._save_config()

    def _activate_row(self, row, _column):
        value = row.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(value, ManagedProcess):
            self.manager.start(value) if not value.running else self.manager.stop(value)

    def _move_row(self, item, group, position=None):
        old = self.manager.group_for(item)
        if item in old.items: old.items.remove(item)
        group.items.append(item)
        self._save_config(); self._refresh_tree()

    def _toggle_processes(self):
        if getattr(self, "_long_press_done", False):
            self._long_press_done = False
            targets = list(self._selected_processes())
            self._restart = (targets, time.monotonic() + 15)
            for item in targets:
                self.manager.stop(item)
            return
        for item in self._selected_processes():
            self.manager.stop(item) if item.running else self.manager.start(item)

    def _press_start(self):
        self._long_press_done = False
        self._hold_started = time.monotonic()
        self.start_button.progress = 0.0
        self._update_hold()
        self._hold.start()

    def _release_start(self):
        if self._hold_started is not None and time.monotonic() - self._hold_started >= 0.65:
            self._update_hold()
        self._hold.stop()
        self._hold_started = None
        self.start_button.progress = None
        self._update_buttons()

    def _restart_ready(self):
        if self._restart is None:
            return
        targets, deadline = self._restart
        pending = []
        for item in targets:
            if item not in self.manager.items:
                continue
            if item.running or item.stopping:
                pending.append(item)
            else:
                self.manager.start(item)
        self._restart = (pending, deadline) if pending and time.monotonic() < deadline else None

    def _update_hold(self):
        if self._hold_started is None:
            return
        elapsed = time.monotonic() - self._hold_started
        if elapsed >= 0.65:
            self._hold.stop()
            self._long_press_done = True
            self._update_buttons()
        self.start_button.progress = min(1.0, elapsed / 0.65)
        self._draw_hold_ring()

    def _draw_hold_ring(self):
        side = self.start_button.iconSize().width()
        ratio = self.start_button.devicePixelRatioF()
        image = QPixmap(round(side * ratio), round(side * ratio))
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        circle = QRectF(2, 2, side - 4, side - 4)
        painter.setPen(QPen(QColor(255, 255, 255, 80), 2))
        painter.drawEllipse(circle)
        painter.setPen(QPen(Qt.GlobalColor.white, 2))
        painter.drawArc(circle, 90 * 16, -round(360 * 16 * self.start_button.progress))
        painter.end()
        self.start_button.setIcon(QIcon(image))

    def _toggle_gui(self):
        for item in self._selected_processes():
            item.gui_mode = {"auto": "show", "show": "hide", "hide": "auto"}[item.gui_mode]
        self._save_config(); self._refresh_status()

    def _toggle_terminal(self):
        item = next(iter(self._selected_processes()), None)
        if self.terminal is None:
            self.terminal = QPlainTextEdit(); self.terminal.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.terminal.destroyed.connect(lambda: setattr(self, "terminal", None))
            original_close = self.terminal.close
            def close_terminal():
                terminal = self.terminal
                self.terminal = None
                original_close()
                terminal.deleteLater()
            self.terminal.close = close_terminal
            self.terminal.setWindowTitle(self.tr_key("terminal_output")); self.terminal.resize(700, 420)
        self.terminal.setPlainText("\n".join(item.lines) if item else "")
        self.terminal.show()

    def _pin(self):
        if self.pinned is None: self.pinned = PinnedWindow(self)
        self.terminal_button.setParent(self.pinned)
        self.terminal_button.show()
        self.pinned.show(); self.hide()

    def _unpin(self):
        if self.pinned is not None:
            self.pinned.hide()
        self.show()

    def _remove(self):
        for item in list(self._selected_processes()): self.manager.remove(item)
        self._save_config(); self._refresh_tree()

    def _edit(self, workflow=False):
        row = self.tree.currentItem(); value = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        if not isinstance(value, ManagedProcess): return
        dialog = ProcessEditor(self, value.spec, workflow=workflow)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result:
            value.spec = dialog.result; self._save_config(); self._refresh_tree()

    def _tree_headings(self):
        self.tree.setHeaderLabels([self.tr_key("name"), self.tr_key("gui"), self.tr_key("state"), "PID"])

    @staticmethod
    def _new_log():
        log = QPlainTextEdit()
        log.setReadOnly(True)
        log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        log.setMaximumBlockCount(4000)
        return log

    def _populate(self):
        self._rendering_tree = True
        role = Qt.ItemDataRole.UserRole
        for group in self.manager.groups:
            parent = QTreeWidgetItem(self.tree, [group.localized_name(self.lang)])
            parent.setData(0, role, group)
            for item in group.items:
                row = QTreeWidgetItem(parent, [item.spec.localized_name(self.lang)])
                row.setData(0, role, item)
                self.rows[id(item)] = row
            parent.setExpanded(group.expanded)
        self._refresh_status()
        self._rendering_tree = False

    def _selected_processes(self):
        selected = {}
        for row in self.tree.selectedItems():
            obj = row.data(0, Qt.ItemDataRole.UserRole)
            for item in (obj,) if isinstance(obj, ManagedProcess) else obj.items:
                selected[id(item)] = item
        return selected.values()

    def _selection_changed(self):
        row = self.tree.currentItem()
        item = row.data(0, Qt.ItemDataRole.UserRole) if row and row.isSelected() else None
        if not isinstance(item, ManagedProcess):
            item = None
        if item is not self._active_log:
            self._active_log = item
            self._log_snapshot = []
            self.log.clear()
            self._render_log()
        self._update_buttons()

    def _update_buttons(self):
        selected = list(self._selected_processes())
        if hasattr(self, "start_button"):
            has_running = any(item.running or item.stopping for item in selected)
            self.start_button.setEnabled(bool(selected))
            key = "stop" if has_running else "start"
            if self._hold_started is not None and self._long_press_done:
                key = "restart_all" if len(selected) > 1 else "restart"
            self.start_button.setText(self.tr_key(key))
            if self._hold_started is None:
                self._icon(self.start_button, "stop" if has_running else "play", "white" if selected else "dark")
        if hasattr(self, "gui_button"):
            modes = {item.gui_mode for item in selected}
            mode = next(iter(modes)) if len(modes) == 1 else "auto"
            self.gui_button.setText(self.tr_key(mode))
            self._icon(self.gui_button, "monitor")

    def _start_selected(self):
        for item in self._selected_processes():
            if not item.running and not item.stopping:
                self.manager.start(item)

    def _stop_selected(self):
        for item in self._selected_processes():
            self.manager.stop(item)

    def _manager_event(self, kind, item, _payload):
        if kind != "line":
            self._status_dirty = True
        if item is self._active_log:
            self._log_dirty = True

    def _refresh_status(self):
        for item in self.manager.items:
            row = self.rows[id(item)]
            if item.stopping:
                state = self.tr_key("stopping")
            elif item.running:
                state = self.tr_key("running")
            elif item.return_code is not None:
                state = f"{self.tr_key('exited_state')} {item.return_code}"
            else:
                state = self.tr_key("idle")
            row.setText(1, state)
            row.setText(2, str(item.process.pid) if item.running else "-")
        self._update_buttons()

    def _render_log(self):
        self.log.setPlaceholderText(self.tr_key("no_process") if self._active_log is None else "")
        lines = list(self._active_log.lines) if self._active_log else []
        if lines == self._log_snapshot:
            return
        bar = self.log.verticalScrollBar()
        offset = bar.value()
        following = offset >= bar.maximum()
        horizontal = self.log.horizontalScrollBar().value()
        previous = self._log_snapshot
        if previous and lines[:len(previous)] == previous:
            self.log.appendPlainText("\n".join(lines[len(previous):]))
        else:
            self.log.setPlainText("\n".join(lines))
        self._log_snapshot = lines
        if following:
            self.log.moveCursor(QTextCursor.MoveOperation.End)
            bar.setValue(bar.maximum())
        else:
            bar.setValue(offset)
        self.log.horizontalScrollBar().setValue(horizontal)

    def _tick(self):
        self.manager.drain_events()
        self._restart_ready()
        if self._status_dirty:
            self._status_dirty = False
            self._refresh_status()
        if self._log_dirty:
            self._log_dirty = False
            self._render_log()

    def closeEvent(self, event):
        self._restart = None
        if any(item.running or item.stopping for item in self.manager.items):
            if QMessageBox.question(self, self.tr_key("exiting"), self.tr_key("confirm_exit"),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if not self.manager.stop_all_and_wait():
                self.statusBar().showMessage(self.tr_key("stopping"))
                event.ignore()
                return
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Integrated Term Qt")
    app.setStyle("Fusion")
    app.setStyleSheet(DIALOG_STYLE)
    try:
        window = QtConsole()
    except (OSError, TypeError, ValueError) as exc:
        QMessageBox.critical(None, "Integrated Term Qt", _text("zh", "invalid_config", error=exc))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

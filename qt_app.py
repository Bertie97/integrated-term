"""Qt desktop entry point for the integrated process console."""

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QRectF, QTimer, Qt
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


BUNDLED_CONFIG_PATH = resource_path("packaging/defaults/processes.json")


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


from qt_dialogs import GroupRemoveDialog, ProcessEditor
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
QTreeWidget QLineEdit { background: white; color: #243954; border: 1px solid #0b67d1;
    border-radius: 4px; padding: 0 4px; }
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


ANSI_COLORS = {
    "color0": "#263a54",
    "color1": "#c0392b",
    "color2": "#20854a",
    "color3": "#a66a00",
    "color4": "#1769aa",
    "color5": "#8e44ad",
    "color6": "#087f8c",
    "color7": "#53657a",
}


class ProcessTree(QTreeWidget):
    def __init__(self, console):
        super().__init__()
        self.console = console
        self.press_pos = None
        self._double_process = False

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
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_pos = event.position().toPoint()
            self._double_process = False
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        pos = event.position().toPoint()
        row = self.itemAt(pos)
        if event.button() == Qt.MouseButton.LeftButton and row and isinstance(row.data(0, Qt.ItemDataRole.UserRole), ManagedProcess):
            self.mousePressEvent(event)
            self._double_process = True
            return
        super().mouseDoubleClickEvent(event)

    def mimeTypes(self):
        return ['application/x-integrated-term-row']

    def mimeData(self, items):
        # Internal drops resolve the selection directly; never serialize process handles.
        data = QMimeData()
        data.setData(self.mimeTypes()[0], b'row')
        return data

    def startDrag(self, actions):
        try:
            super().startDrag(actions)
        finally:
            # Native drags can consume the release, even when cancelled.
            self.press_pos = None

    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint()
        start = self.press_pos
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or start is None:
            return
        self.press_pos = None
        row = self.itemAt(pos)
        if (pos - start).manhattanLength() >= QApplication.startDragDistance() or row is not self.itemAt(start):
            return
        item = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        if isinstance(item, ManagedProcess) and self.columnAt(pos.x()) == self.columnAt(start.x()) == 1:
            if not self._double_process:
                self.console._cycle_gui([item])
        elif self._double_process and row:
            self.console._activate_row(row, self.columnAt(pos.x()))
        else:
            self.console._selection_changed()

    def keyPressEvent(self, event):
        if self.state() != QAbstractItemView.State.EditingState and not event.modifiers():
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.console._start_selected()
                return
            if event.key() == Qt.Key.Key_Space:
                self.console._edit()
                return
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.console._remove()
                return
        super().keyPressEvent(event)

    def _drag_sources(self):
        current = self.currentItem()
        if current is None:
            return []
        current_obj = current.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(current_obj, ProcessGroup):
            return [current_obj]
        if not isinstance(current_obj, ManagedProcess):
            return []
        selected = {
            id(row.data(0, Qt.ItemDataRole.UserRole))
            for row in self.selectedItems()
            if isinstance(row.data(0, Qt.ItemDataRole.UserRole), ManagedProcess)
        }
        if id(current_obj) in selected and len(selected) > 1:
            return [item for item in self.console.manager.items if id(item) in selected]
        return [current_obj]

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        sources = self._drag_sources()
        if not sources:
            event.ignore()
            return
        row = self.itemAt(event.position().toPoint())
        position = self.dropIndicatorPosition()
        target = row.data(0, Qt.ItemDataRole.UserRole) if row is not None else None
        source = sources[0] if len(sources) == 1 else sources
        if target is None or target not in sources:
            self.console._move_row(source, target, position)
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()


class PinnedWindow(QDialog):
    def __init__(self, console):
        super().__init__(console, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.console = console
        self.setWindowTitle(console.tr_key("app_title"))
        self.setWindowIcon(console.windowIcon())
        self.setStyleSheet(STYLE)
        self.resize(520, 560)
        self.setMinimumSize(380, 320)
        self.body_layout = QVBoxLayout(self)
        self.body_layout.setContentsMargins(10, 10, 10, 10)
        console._quit_shortcut(self)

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
        self.uv_path = None
        self._unpinning = False
        self._saved_split_sizes = None
        self.labels = []
        self._restart = None
        self._rendering_tree = False
        self._hold_started = None
        self._active_log = None
        self._window_selection = set()
        self._window_focus = None
        self._status_flashes = {}
        self._log_snapshot = []
        self._terminal_snapshot = []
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
        if self.pinned is not None and self.pinned.isVisible():
            return self.pinned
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
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemExpanded.connect(lambda row: self._expanded(row, True))
        self.tree.itemCollapsed.connect(lambda row: self._expanded(row, False))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDropIndicatorShown(True)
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
        shortcut = QShortcut(key, window, self.close)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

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
        self._rendering_tree = True
        try:
            for index in range(self.tree.topLevelItemCount()):
                parent = self.tree.topLevelItem(index)
                group = parent.data(0, Qt.ItemDataRole.UserRole)
                parent.setText(0, group.localized_name(self.lang))
                for item in group.items:
                    self.rows[id(item)].setText(0, item.spec.localized_name(self.lang))
        finally:
            self._rendering_tree = False
        for widget, key in self.labels:
            widget.setText(self.tr_key(key))
        self.setWindowTitle(self.tr_key("app_title"))
        if self.pinned is not None:
            self.pinned.setWindowTitle(self.tr_key("app_title"))
        self.pin_button.setToolTip(self.tr_key("pin_hint"))
        self._refresh_status()
        self._render_log()

    def _choose_root(self):
        value = QFileDialog.getExistingDirectory(self, self.tr_key("set_root"), str(self.manager.root_dir))
        if value:
            self.root_dir = Path(value)
            self.manager.root_dir = self.root_dir
            self.root_label.setText(value)
            self._save_config()

    def _import_config(self):
        value, _ = QFileDialog.getOpenFileName(self, self.tr_key("import_config"), str(self.root_dir), "JSON (*.json)")
        if not value:
            return
        try:
            raw = json.loads(Path(value).read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Expected a JSON configuration object")
            root_dir = resolve_config_path(raw.get("root_dir", str(self.root_dir)), self.manager.runtime.target)
            groups = parse_process_groups(raw, root_dir)
            validate_macro_cycles([item.spec for group in groups for item in group.items])
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            QMessageBox.critical(
                self.dialog_parent(),
                self.tr_key("import_failed"),
                self.tr_key("invalid_config", error=exc),
            )
            return
        self.manager.stop_all_and_wait()
        self.manager.groups = groups
        self.root_dir = root_dir
        self.manager.root_dir = root_dir
        self.root_label.setText(str(root_dir))
        self._active_log = None
        self._log_snapshot = []
        self.log.clear()
        self._save_config()
        self._refresh_tree(selected_objects=[])
        self._render_log()
        self.status.setText(self.tr_key("imported", items=len(self.manager.items), groups=len(self.manager.groups)))

    def _export_config(self):
        value, _ = QFileDialog.getSaveFileName(self, self.tr_key("export_config"), "processes.json", "JSON (*.json)")
        if value:
            old = self.config_path
            self.config_path = Path(value)
            self._save_config()
            self.config_path = old

    def _choose_uv(self):
        title = "选择 uv 可执行文件" if self.lang == "zh" else "Select uv executable"
        file_filter = "uv (uv.exe uv);;All Files (*)" if self.manager.runtime.is_windows else "All Files (*)"
        start_dir = str(self.uv_path.parent) if self.uv_path else str(self.root_dir)
        value, _ = QFileDialog.getOpenFileName(self.dialog_parent(), title, start_dir, file_filter)
        if not value:
            return None
        self.uv_path = Path(value)
        self.status.setText(f"uv: {self.uv_path}")
        return str(self.uv_path)

    def _validate_candidate(self, candidate=None, replacing=None) -> bool:
        existing_names = set()
        for item in self.manager.items:
            if item is replacing:
                continue
            for name in (item.spec.name, item.spec.name_zh, item.spec.name_en):
                if name and name.strip():
                    existing_names.add(name.strip())
        if candidate is not None:
            candidate_names = {
                name.strip()
                for name in (candidate.name, candidate.name_zh, candidate.name_en)
                if name and name.strip()
            }
            duplicates = sorted(candidate_names & existing_names)
            if duplicates:
                conflict = ", ".join(duplicates)
                detail = (
                    f"进程名称重复：{conflict}"
                    if self.lang == "zh"
                    else f"Duplicate process name: {conflict}"
                )
                QMessageBox.critical(
                    self.dialog_parent(),
                    self.tr_key("save_failed"),
                    self.tr_key("invalid_config", error=detail),
                )
                return False
        specs = [item.spec for item in self.manager.items if item is not replacing]
        if candidate is not None:
            specs.append(candidate)
        try:
            validate_macro_cycles(specs)
        except ValueError as exc:
            QMessageBox.critical(
                self.dialog_parent(),
                self.tr_key("save_failed"),
                self.tr_key("invalid_config", error=exc),
            )
            return False
        return True

    def _selection_anchor(self):
        selected = self.tree.selectedItems()
        if not selected:
            return None
        current = self.tree.currentItem()
        row = current if current in selected else selected[-1]
        value = row.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(value, ManagedProcess) and value in self.manager.items:
            return value
        if isinstance(value, ProcessGroup) and value in self.manager.groups:
            return value
        return None

    def _begin_group_rename(self, group):
        row = self.group_rows.get(id(group))
        if row is not None and self._is_group_renamable(group):
            self.tree.scrollToItem(row)
            self.tree.editItem(row, 0)

    def _add(self, workflow=False):
        dialog = ProcessEditor(self, workflow=workflow)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result:
            if self.lang == "zh":
                dialog.result.name_zh = dialog.result.name
            else:
                dialog.result.name_en = dialog.result.name
            if not self._validate_candidate(dialog.result):
                return
            if not dialog.result.workflow:
                dialog.result.lsl_streams = scan_lsl_streams(dialog.result.command, self.root_dir)
            anchor = self._selection_anchor()
            if isinstance(anchor, ManagedProcess):
                group = self.manager.group_for(anchor)
                index = group.items.index(anchor) + 1
            elif isinstance(anchor, ProcessGroup):
                group = anchor
                index = None
            else:
                group = None
                index = None
            item = self.manager.add(dialog.result, group, index)
            target_group = self.manager.group_for(item)
            target_group.expanded = True
            self._save_config()
            self._refresh_tree(selected_objects=[item])
            row = self.rows.get(id(item))
            if row is not None:
                self.tree.scrollToItem(row)

    def _add_group(self):
        anchor = self._selection_anchor()
        if isinstance(anchor, ManagedProcess):
            anchor_group = self.manager.group_for(anchor)
        elif isinstance(anchor, ProcessGroup):
            anchor_group = anchor
        else:
            anchor_group = None
        insert_at = self.manager.groups.index(anchor_group) + 1 if anchor_group is not None else None
        group = self.manager.add_group(self.tr_key("new_group"), insert_at)
        self._save_config()
        self._refresh_tree(selected_objects=[group])
        row = self.group_rows.get(id(group))
        if row is not None:
            self.tree.scrollToItem(row)
            QTimer.singleShot(0, lambda group=group: self._begin_group_rename(group))

    def _refresh_tree(self, selected_objects=None):
        if selected_objects is None:
            selected_objects = [
                row.data(0, Qt.ItemDataRole.UserRole)
                for row in self.tree.selectedItems()
            ]
        self.tree.clear()
        self.rows.clear()
        self.group_rows.clear()
        self._populate()
        last_row = None
        for obj in selected_objects:
            row = self.rows.get(id(obj)) if isinstance(obj, ManagedProcess) else self.group_rows.get(id(obj))
            if row is not None:
                row.setSelected(True)
                last_row = row
        if last_row is not None:
            self.tree.setCurrentItem(last_row)

    def _expanded(self, row, expanded):
        if self._rendering_tree:
            return
        group = row.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(group, ProcessGroup):
            group.expanded = expanded
            self._save_config()

    @staticmethod
    def _is_group_renamable(group):
        return isinstance(group, ProcessGroup) and not group.locked and group.name != "无分组"

    def _activate_row(self, row, _column):
        value = row.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(value, ProcessGroup):
            if self._is_group_renamable(value):
                self.tree.editItem(row, 0)
            return
        if isinstance(value, ManagedProcess):
            if value.stopping:
                return
            if not value.running:
                self._start_item(value)
                return
            key = id(value)
            timer = self._status_flashes.get(key)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                def restore():
                    self._status_flashes.pop(key, None)
                    self._paint_status_flash(key, False)
                    timer.deleteLater()
                timer.timeout.connect(restore)
                self._status_flashes[key] = timer
            self._paint_status_flash(key, True)
            timer.start(280)

    def _paint_status_flash(self, key, active):
        row = self.rows.get(key)
        if row is not None:
            font = row.font(2)
            font.setBold(active)
            row.setFont(2, font)
            row.setData(2, Qt.ItemDataRole.BackgroundRole, QColor('#c6efd6') if active else None)

    def _item_changed(self, row, column):
        if self._rendering_tree or column != 0:
            return
        group = row.data(0, Qt.ItemDataRole.UserRole)
        if not self._is_group_renamable(group):
            return
        name = row.text(0).strip()
        current = group.localized_name(self.lang)
        if not name:
            self._rendering_tree = True
            try:
                row.setText(0, current)
            finally:
                self._rendering_tree = False
            return
        if self.lang == "zh":
            group.name_zh = name
        else:
            group.name_en = name
        if row.text(0) != name:
            self._rendering_tree = True
            try:
                row.setText(0, name)
            finally:
                self._rendering_tree = False
        self._save_config()

    def _move_row(self, source, target, position=None):
        above = QAbstractItemView.DropIndicatorPosition.AboveItem
        below = QAbstractItemView.DropIndicatorPosition.BelowItem
        on_viewport = QAbstractItemView.DropIndicatorPosition.OnViewport
        groups = self.manager.groups
        if not groups:
            return False

        if isinstance(source, ProcessGroup):
            if source not in groups:
                return False
            old_order = list(groups)
            if target is None or position == on_viewport:
                groups.remove(source)
                groups.append(source)
            else:
                if isinstance(target, ManagedProcess):
                    target_group = self.manager.group_for(target)
                    effective_pos = below
                elif isinstance(target, ProcessGroup):
                    target_group = target
                    effective_pos = position
                else:
                    return False
                if target_group is source or target_group not in groups:
                    return False
                groups.remove(source)
                target_idx = groups.index(target_group)
                insert_at = target_idx + 1 if effective_pos == below else target_idx
                groups.insert(insert_at, source)
            if groups == old_order:
                return False
            self._save_config()
            self._refresh_tree(selected_objects=[source])
            return True

        items = [source] if isinstance(source, ManagedProcess) else [
            item for item in source if isinstance(item, ManagedProcess)
        ]
        if not items or target in items:
            return False
        before = [(group, list(group.items)) for group in groups]
        if target is None or position == on_viewport:
            dest_group = groups[-1]
            for item in items:
                old = self.manager.group_for(item)
                if item in old.items:
                    old.items.remove(item)
            insert_at = len(dest_group.items)
        elif isinstance(target, ManagedProcess):
            dest_group = self.manager.group_for(target)
            for item in items:
                old = self.manager.group_for(item)
                if item in old.items:
                    old.items.remove(item)
            target_idx = dest_group.items.index(target)
            insert_at = target_idx + 1 if position == below else target_idx
        elif isinstance(target, ProcessGroup):
            if target not in groups:
                return False
            for item in items:
                old = self.manager.group_for(item)
                if item in old.items:
                    old.items.remove(item)
            if position == above:
                group_idx = groups.index(target)
                if group_idx > 0:
                    dest_group = groups[group_idx - 1]
                    insert_at = len(dest_group.items)
                else:
                    dest_group = target
                    insert_at = 0
            elif position == below:
                dest_group = target
                insert_at = 0
            else:
                dest_group = target
                insert_at = len(dest_group.items)
        else:
            return False

        for offset, item in enumerate(items):
            dest_group.items.insert(insert_at + offset, item)
        after = [(group, list(group.items)) for group in groups]
        if after == before:
            return False
        self._save_config()
        self._refresh_tree(selected_objects=items)
        return True

    def _start_item(self, item):
        self.manager.start(item)
        if item.running:
            self._sync_gui_visibility(focus_item=item)
            QTimer.singleShot(800, lambda item=item: self._focus_selected_window(item))

    def _toggle_processes(self):
        if getattr(self, "_long_press_done", False):
            self._long_press_done = False
            targets = list(self._selected_processes())
            self._restart = (targets, time.monotonic() + 15)
            for item in targets:
                self.manager.stop(item)
            return
        for item in self._selected_processes():
            self.manager.stop(item) if item.running else self._start_item(item)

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
                self._start_item(item)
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

    def _desired_gui_visibility(self, item, selected_ids=None):
        if item.gui_mode == "show":
            return True
        if item.gui_mode == "hide":
            return False
        if selected_ids is None:
            selected_ids = {id(proc) for proc in self._selected_processes()}
        return id(item) in selected_ids and item.running

    def _sync_gui_visibility(self, focus_item=None):
        if self.tree.press_pos is not None:
            return
        selected_ids = self._window_selection
        for item in self.manager.items:
            if item.running:
                visible = self._desired_gui_visibility(item, selected_ids)
                self.window_controller.set_visible(item, visible, focus=visible and item is focus_item)

    def _focus_selected_window(self, item):
        if self.tree.press_pos is not None:
            return
        selected_ids = self._window_selection
        if item.running and id(item) in selected_ids and self._desired_gui_visibility(item, selected_ids):
            self.window_controller.set_visible(item, True, focus=True)

    def _toggle_gui(self):
        self._cycle_gui(list(self._selected_processes()))

    def _cycle_gui(self, selected):
        if not selected:
            return
        for item in selected:
            item.gui_mode = {"auto": "show", "show": "hide", "hide": "auto"}[item.gui_mode]
        self._save_config()
        self._window_selection = {id(proc) for proc in self._selected_processes()}
        self._window_focus = self._active_log
        self._refresh_status()

    def _toggle_terminal(self):
        if self.terminal is None:
            self.terminal = self._new_log()
            self.terminal.setParent(self.dialog_parent(), Qt.WindowType.Tool)
            self.terminal.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
            self.terminal.setStyleSheet(STYLE)
            self.terminal.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.terminal.installEventFilter(self)
            self.terminal.setWindowTitle(self.tr_key("terminal_output"))
            self.terminal.resize(700, 420)
            shortcut = QShortcut(QKeySequence("Ctrl+Q"), self.terminal, self.terminal.close)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._terminal_snapshot = []
        self._render_terminal_log(reset=True)
        self.terminal.show()
        self.terminal.raise_()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close and watched is self.terminal:
            self.terminal = None
            self._terminal_snapshot = []
        return super().eventFilter(watched, event)

    def _pin(self):
        if self.pinned is not None and self.pinned.isVisible():
            self._unpin()
            return
        if self.pinned is None:
            self.pinned = PinnedWindow(self)
        self._saved_split_sizes = self._split.sizes()
        self.add_actions.hide()
        self.terminal_button.show()
        self.pinned.body_layout.addWidget(self.process_panel)
        self.process_panel.show()
        self.pinned.show()
        self.pinned.raise_()
        self.pinned.activateWindow()
        self.hide()

    def _unpin(self):
        if self._unpinning:
            return
        self._unpinning = True
        try:
            if self.terminal is not None:
                self.terminal.close()
            self.terminal_button.hide()
            self.add_actions.show()
            if self.process_panel.parent() is not self._split:
                self._split.insertWidget(0, self.process_panel)
                if self._saved_split_sizes:
                    self._split.setSizes(self._saved_split_sizes)
            self.process_panel.show()
            if self.pinned is not None and self.pinned.isVisible():
                self.pinned.hide()
            self.show()
            self.raise_()
            self.activateWindow()
        finally:
            self._unpinning = False

    def _selected_groups(self):
        groups = []
        seen = set()
        for row in self.tree.selectedItems():
            obj = row.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(obj, ProcessGroup) and id(obj) not in seen:
                seen.add(id(obj))
                groups.append(obj)
        return groups

    def _selected_direct_processes(self):
        items = []
        seen = set()
        for row in self.tree.selectedItems():
            obj = row.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(obj, ManagedProcess) and id(obj) not in seen:
                seen.add(id(obj))
                items.append(obj)
        return items

    def _remove(self):
        selected_groups = self._selected_groups()
        if selected_groups:
            groups = [group for group in selected_groups if not group.locked and group.name != "无分组"]
            if not groups:
                return
            if any(item.running or item.stopping for group in groups for item in group.items):
                QMessageBox.warning(
                    self.dialog_parent(),
                    self.tr_key("cannot_remove_group"),
                    self.tr_key("stop_group_first"),
                )
                return
            dialog = GroupRemoveDialog(self, len(groups))
            dialog.exec()
            if dialog.result == "cancel":
                return
            for group in groups:
                self.manager.remove_group(group, remove_items=(dialog.result == "delete"))
            if self._active_log not in self.manager.items:
                self._active_log = None
                self._log_snapshot = []
                self.log.clear()
            self._save_config()
            self._refresh_tree(selected_objects=[])
            self._render_log()
            return
        removable = [
            item for item in self._selected_direct_processes()
            if not item.running and not item.stopping
        ]
        if not removable:
            return
        answer = QMessageBox.question(
            self.dialog_parent(),
            self.tr_key("remove_process"),
            self.tr_key("confirm_remove", count=len(removable)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        removed = False
        for item in removable:
            removed = self.manager.remove(item) or removed
        if removed:
            if self._active_log not in self.manager.items:
                self._active_log = None
                self._log_snapshot = []
                self.log.clear()
            self._save_config()
            self._refresh_tree(selected_objects=[])
            self._render_log()

    def _edit(self, workflow=False):
        if self._selected_groups():
            return
        direct = self._selected_direct_processes()
        if len(direct) == 1:
            value = direct[0]
        elif not self.tree.selectedItems():
            row = self.tree.currentItem()
            value = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        else:
            return
        if not isinstance(value, ManagedProcess):
            return
        readonly = bool(value.running or value.stopping)
        is_workflow = bool(workflow or value.spec.workflow or is_workflow_command(value.spec.command))
        dialog = ProcessEditor(self, value.spec, workflow=is_workflow, readonly=readonly)
        if dialog.exec() == QDialog.DialogCode.Accepted and not readonly and dialog.result:
            if not self._validate_candidate(dialog.result, replacing=value):
                return
            if not dialog.result.workflow:
                dialog.result.lsl_streams = scan_lsl_streams(dialog.result.command, self.root_dir)
            else:
                dialog.result.lsl_streams = []
            value.spec = dialog.result
            self._save_config()
            self._refresh_tree(selected_objects=[value])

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
            flags = parent.flags() | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
            if self._is_group_renamable(group):
                flags |= Qt.ItemFlag.ItemIsEditable
            else:
                flags &= ~Qt.ItemFlag.ItemIsEditable
            parent.setFlags(flags)
            self.group_rows[id(group)] = parent
            for item in group.items:
                row = QTreeWidgetItem(parent, [item.spec.localized_name(self.lang)])
                row.setData(0, role, item)
                row.setFlags(
                    (row.flags() | Qt.ItemFlag.ItemIsDragEnabled)
                    & ~Qt.ItemFlag.ItemIsDropEnabled
                    & ~Qt.ItemFlag.ItemIsEditable
                )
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
        if self.tree.press_pos is None:
            self._window_selection = {id(proc) for proc in self._selected_processes()}
            self._window_focus = item
            self._sync_gui_visibility(focus_item=item)
        self._update_buttons()

    def _update_buttons(self):
        selected = list(self._selected_processes())
        selected_groups = self._selected_groups()
        direct_processes = self._selected_direct_processes()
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
            self.gui_button.setEnabled(bool(selected and any(item.running for item in selected)))
        if hasattr(self, "edit_button"):
            can_edit = not selected_groups and len(direct_processes) == 1
            running_target = can_edit and (direct_processes[0].running or direct_processes[0].stopping)
            self.edit_button.setText(self.tr_key("configure" if running_target else "edit"))
            self._icon(self.edit_button, "monitor" if running_target else "edit")
            self.edit_button.setEnabled(can_edit)
        if hasattr(self, "remove_button"):
            can_remove = any(not group.locked and group.name != "无分组" for group in selected_groups) or bool(direct_processes)
            self.remove_button.setEnabled(can_remove)

    def _start_selected(self):
        for item in self._selected_processes():
            if not item.running and not item.stopping:
                self._start_item(item)

    def _stop_selected(self):
        for item in self._selected_processes():
            self.manager.stop(item)

    def _manager_event(self, kind, item, _payload):
        if kind != "line":
            self._status_dirty = True
        if item is self._active_log:
            self._log_dirty = True

    def _refresh_status(self):
        gui_icons = {"auto": "◩", "show": "▣", "hide": "▢"}
        for item in self.manager.items:
            row = self.rows.get(id(item))
            if row is None:
                continue
            if item.stopping:
                state = self.tr_key("stopping")
            elif item.running:
                state = self.tr_key("running")
            elif item.return_code is not None:
                state = f"{self.tr_key('exited_state')} {item.return_code}"
            else:
                state = self.tr_key("idle")
            row.setText(1, gui_icons.get(item.gui_mode, "◩"))
            row.setText(2, state)
            row.setText(3, str(item.process.pid) if item.running else "-")
        self._sync_gui_visibility(focus_item=self._window_focus)
        self._update_buttons()

    @staticmethod
    def _ansi_format(tag: str) -> QTextCharFormat:
        fmt = QTextCharFormat()
        if tag == "bold":
            fmt.setFontWeight(QFont.Weight.Bold)
            fmt.setForeground(QColor("#263a54"))
        elif tag == "dim":
            fmt.setForeground(QColor("#7d8da3"))
        elif tag in ANSI_COLORS:
            fmt.setForeground(QColor(ANSI_COLORS[tag]))
        else:
            fmt.setForeground(QColor("#263a54"))
        return fmt

    @classmethod
    def _append_ansi_lines(cls, widget: QPlainTextEdit, lines: list[str], *, reset: bool, has_existing: bool = False):
        if reset:
            widget.clear()
        if not lines:
            return
        cursor = widget.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        needs_newline = not reset and has_existing
        for index, line in enumerate(lines):
            if needs_newline or index > 0:
                cursor.insertText("\n", cls._ansi_format("normal"))
            for text, tag in ansi_segments(line):
                cursor.insertText(text, cls._ansi_format(tag))

    @classmethod
    def _render_log_widget(cls, widget: QPlainTextEdit, snapshot: list[str], lines: list[str], *, force_reset: bool = False) -> list[str]:
        if not force_reset and lines == snapshot:
            return snapshot
        bar = widget.verticalScrollBar()
        offset = bar.value()
        following = offset >= bar.maximum()
        horizontal = widget.horizontalScrollBar().value()
        if not force_reset and snapshot and lines[:len(snapshot)] == snapshot:
            cls._append_ansi_lines(widget, lines[len(snapshot):], reset=False, has_existing=True)
        else:
            cls._append_ansi_lines(widget, lines, reset=True, has_existing=False)
        if following:
            widget.moveCursor(QTextCursor.MoveOperation.End)
            bar.setValue(bar.maximum())
        else:
            bar.setValue(offset)
        widget.horizontalScrollBar().setValue(horizontal)
        return lines

    def _render_terminal_log(self, *, reset: bool = False):
        if self.terminal is None:
            return
        item = self._active_log or next(iter(self._selected_processes()), None)
        title = self.tr_key("terminal_output")
        if item is not None:
            title = f"{title} - {item.spec.localized_name(self.lang)}"
        self.terminal.setWindowTitle(title)
        self.terminal.setPlaceholderText(self.tr_key("no_process") if item is None else "")
        lines = list(item.lines) if item else []
        self._terminal_snapshot = self._render_log_widget(
            self.terminal, self._terminal_snapshot, lines, force_reset=reset
        )

    def _render_log(self):
        self.log.setPlaceholderText(self.tr_key("no_process") if self._active_log is None else "")
        if self._active_log is None:
            self.log_status.setText(self.tr_key("no_process"))
        else:
            suffix = self.tr_key("running") if self._active_log.running else self.tr_key("stopped")
            self.log_status.setText(
                f"{self._active_log.spec.localized_name(self.lang)}  /  "
                f"{len(self._active_log.lines)} {self.tr_key('lines')} / {suffix}"
            )
        lines = list(self._active_log.lines) if self._active_log else []
        self._log_snapshot = self._render_log_widget(self.log, self._log_snapshot, lines)
        self._render_terminal_log()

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
                self.status.setText(self.tr_key("stopping"))
                event.ignore()
                return
        if self.terminal is not None:
            self.terminal.close()
        if self.pinned is not None and self.pinned.isVisible():
            self.pinned.hide()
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

"""Configuration dialogs for the Qt console."""

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout,
)

from legacy.tk_app import (
    ProcessSpec, SLEEP_MACRO_TITLE, _apply_macro_arguments, is_workflow_command,
    parse_duration, parse_macro_line, probe_language_support, workflow_plain_text,
)


class ProcessEditor(QDialog):
    def __init__(self, console, initial=None, *, workflow=False, readonly=False):
        super().__init__(console.dialog_parent())
        self.console, self.initial = console, initial
        self.workflow, self.result = workflow, None
        self._workflow_source = None
        self.readonly = readonly
        t = console.tr_key
        self.setWindowTitle(t("process_config" if readonly else "workflow_title" if workflow else
                              "edit_process_title" if initial else "add_process_title"))
        self.resize(700 if workflow else 600, 390)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(t("process_name")))
        self.name = QLineEdit(initial.localized_name(console.lang) if initial else "")
        self.name.setReadOnly(readonly)
        layout.addWidget(self.name)
        self.text = QPlainTextEdit(initial.command if initial else "")
        self.text.setReadOnly(readonly)
        self.text.setTabChangesFocus(True)
        if workflow:
            self._build_workflow(layout)
        else:
            self.supports = QCheckBox(t("supports_lang"))
            self.supports.setObjectName("languageSupport")
            self.supports.setChecked(bool(initial and initial.supports_lang))
            self.supports.setEnabled(not readonly)
            self.supports_changed = False
            self.supports.clicked.connect(self._mark_supports_changed)
            layout.addWidget(self.supports)
            self.other_key = "name_en" if console.lang == "zh" else "name_zh"
            other_label = QLabel(t("other_process_name"))
            self.other_name = QLineEdit((getattr(initial, self.other_key) or "") if initial else "")
            self.other_name.setReadOnly(readonly)
            other_label.setBuddy(self.other_name)
            for widget in (other_label, self.other_name):
                layout.addWidget(widget)
                widget.setVisible(self.supports.isChecked())
                self.supports.toggled.connect(widget.setVisible)
            layout.addWidget(QLabel(t("cli_command")))
            layout.addWidget(self.text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close if readonly else
                                   QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        captions = ((QDialogButtonBox.StandardButton.Close, "close"),) if readonly else (
            (QDialogButtonBox.StandardButton.Save, "save"), (QDialogButtonBox.StandardButton.Cancel, "cancel"))
        for role, key in captions:
            buttons.button(role).setText(t(key))
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _mark_supports_changed(self):
        self.supports_changed = True

    def _build_workflow(self, layout):
        t = self.console.tr_key
        panes = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        panes.addLayout(left, 1)
        panes.addLayout(right, 2)
        left.addWidget(QLabel(t("workflow_available")))
        self.available = QListWidget()
        self.available.addItem("[sleep](1s)")
        for item in self.console.manager.items:
            if item.spec is not self.initial:
                self.available.addItem(f"[{item.spec.localized_name(self.console.lang)}]()")
        self.available.itemDoubleClicked.connect(lambda row: None if self.readonly else self.steps.addItem(row.text()))
        self.available.setEnabled(not self.readonly)
        left.addWidget(self.available)
        right.addWidget(QLabel(t("workflow_item")))
        self.stack = QStackedWidget()
        self.steps = QListWidget()
        self.steps.setDragDropMode(
            QListWidget.DragDropMode.NoDragDrop if self.readonly else QListWidget.DragDropMode.InternalMove
        )
        self.steps.itemDoubleClicked.connect(self._edit_args)
        self.steps.addItems(self._lines(self.text.toPlainText()))
        self.stack.addWidget(self.steps)
        self.stack.addWidget(self.text)
        right.addWidget(self.stack, 1)
        layout.addLayout(panes, 1)
        actions = QHBoxLayout()
        self.toggle = QPushButton(t("plain_text_edit"))
        self.toggle.clicked.connect(self._toggle_editor)
        self.remove = QPushButton(t("remove_item"))
        self.remove.setEnabled(not self.readonly)
        self.remove.clicked.connect(self._remove_step)
        actions.addStretch()
        actions.addWidget(self.toggle)
        actions.addWidget(self.remove)
        layout.addLayout(actions)

    @staticmethod
    def _lines(text):
        return [line.strip() for line in text.splitlines() if line.strip()]

    def _remove_step(self):
        if self.readonly:
            return
        if self.steps.currentRow() >= 0:
            self.steps.takeItem(self.steps.currentRow())

    def _command(self):
        if self.workflow and self.stack.currentIndex() == 0:
            return "\n".join(self.steps.item(i).text() for i in range(self.steps.count()))
        return self.text.toPlainText().strip()

    def _toggle_editor(self):
        t = self.console.tr_key
        if self.stack.currentIndex() == 0:
            source = self._command()
            self._workflow_source = source
            self.text.setPlainText(workflow_plain_text(source, [item.spec for item in self.console.manager.items if item.spec is not self.initial], self.console.root_dir, self.console.manager.runtime.target))
            self.stack.setCurrentIndex(1)
            self.toggle.setText(t("workflow_edit"))
        else:
            self.steps.clear()
            self.steps.addItems(self._lines(self._workflow_source or self.text.toPlainText()))
            self.stack.setCurrentIndex(0)
            self.toggle.setText(t("plain_text_edit"))
        self.available.setEnabled(not self.readonly and self.stack.currentIndex() == 0)
        self.remove.setEnabled(not self.readonly and self.stack.currentIndex() == 0)

    def _edit_args(self, row):
        if self.readonly:
            return
        parsed = parse_macro_line(row.text())
        if parsed is None:
            return
        title, args = parsed
        label = self.console.tr_key("sleep_seconds") if title.lower() == SLEEP_MACRO_TITLE else f"[{title}](...)"
        value, ok = QInputDialog.getText(self, self.windowTitle(), label, text=args)
        if not ok:
            return
        updated = value.strip()
        try:
            if title.lower() == SLEEP_MACRO_TITLE:
                parse_duration(updated)
            else:
                _apply_macro_arguments("", updated)
        except ValueError as exc:
            QMessageBox.warning(self, self.console.tr_key("incomplete"), str(exc))
            return
        row.setText(f"[{title}]({updated})")

    def _save(self):
        if self.readonly:
            return
        name, command = self.name.text().strip(), self._command()
        t = self.console.tr_key
        if not name or not command:
            QMessageBox.warning(self, t("incomplete"), t("invalid_workflow" if self.workflow else "fill_required"))
            return
        supports = self.initial.supports_lang if self.initial else None
        if not self.workflow:
            supports = self.supports.isChecked() if self.supports_changed or supports is not None else probe_language_support(
                command, self.console.manager.root_dir, self.console.manager.runtime.target)
        spec = self.initial or ProcessSpec(name, command)
        self.result = replace(spec, command=command, supports_lang=supports, workflow=is_workflow_command(command))
        if not self.initial or name != spec.localized_name(self.console.lang):
            setattr(self.result, "name_" + self.console.lang, name)
        if not self.workflow and self.supports.isChecked():
            setattr(self.result, self.other_key, self.other_name.text().strip() or None)
        self.accept()


class GroupRemoveDialog(QDialog):
    def __init__(self, console, group_count: int):
        super().__init__(console.dialog_parent())
        t = console.tr_key
        self.result = "cancel"
        self.setWindowTitle(t("remove_group"))
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(t("remove_group_question", count=group_count)))
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.release_button = QPushButton(t("release"))
        self.cancel_button = QPushButton(t("no"))
        self.delete_button = QPushButton(t("yes"))
        self.release_button.clicked.connect(lambda: self._choose("release"))
        self.cancel_button.clicked.connect(lambda: self._choose("cancel"))
        self.delete_button.clicked.connect(lambda: self._choose("delete"))
        for button in (self.release_button, self.cancel_button, self.delete_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def _choose(self, value: str):
        self.result = value
        if value == "cancel":
            self.reject()
        else:
            self.accept()

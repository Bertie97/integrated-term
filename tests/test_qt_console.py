import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Qt preview dependencies not installed")
class QtConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.application = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])

    def test_reference_layout_and_configuration_controls(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QMenuBar, QToolBar
        from qt_app import QtConsole
        from qt_dialogs import ProcessEditor
        from version import VERSION_STRING

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "First", "name_zh": "第一组", "name_en": "First", "processes": [
                    {"name": "Test", "name_zh": "测试", "name_en": "Test", "command": "echo test"}]},
                {"name": "Second", "processes": []},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                self.assertFalse(window.findChildren(QMenuBar))
                self.assertFalse(window.findChildren(QToolBar))
                self.assertFalse(hasattr(window, "uv_button"))
                self.assertEqual(window.version.text(), f"v{VERSION_STRING}")
                self.assertFalse(window.logo.pixmap().isNull())
                self.assertEqual(window.tree.columnCount(), 4)
                for button in (window.root_button, window.import_button, window.export_button,
                               window.add_button, window.workflow_button, window.group_button,
                               window.pin_button, window.gui_button, window.edit_button, window.remove_button):
                    self.assertTrue(button.isVisible(), button.text())
                new_root = root / "project"
                new_root.mkdir()
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(new_root)) as dialog:
                    window.root_button.click()
                    dialog.assert_called_once()
                self.assertEqual(window.root_label.text(), str(new_root))
                saved = json.loads(path.read_text(encoding="utf-8"))["groups"][0]
                self.assertEqual((saved["name_zh"], saved["name_en"]), ("第一组", "First"))
                proc = saved["processes"][0]
                self.assertEqual((proc["name_zh"], proc["name_en"]), ("测试", "Test"))
                parent = window.tree.topLevelItem(0)
                row = parent.child(0)
                window.tree.setCurrentItem(row)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["root_dir"], str(new_root))
                window.language_button.click()
                self.assertEqual(window.root_button.text(), "Set Root")
                self.assertEqual(window.pin_button.text(), "Pin")
                spec = window.manager.items[0].spec
                editor = ProcessEditor(window, spec)
                editor.show()
                self.assertFalse(editor.other_name.isVisible())
                editor.supports.click()
                self.assertTrue(editor.other_name.isVisible())
                self.assertEqual(editor.other_name.text(), "测试")
                editor.other_name.setText("新名称")
                editor._save()
                self.assertTrue(editor.result.supports_lang)
                self.assertEqual(editor.result.name_zh, "新名称")
                self.assertEqual(editor.result.name_en, "Test")
                self.assertEqual((parent.text(0), row.text(0)), ("First", "Test"))
                self.assertIs(window.tree.currentItem(), row)
                self.assertEqual(window.pin_button.toolTip(), "Keep the process list on top")
                window.language_button.click()
                self.assertEqual(window.pin_button.text(), "置顶")
                chinese_editor = ProcessEditor(window, editor.result)
                chinese_editor.show()
                self.assertTrue(chinese_editor.other_name.isVisible())
                self.assertEqual(chinese_editor.other_name.text(), "Test")
                chinese_editor.supports.click()
                self.assertFalse(chinese_editor.other_name.isVisible())
                chinese_editor._save()
                self.assertEqual(chinese_editor.result.name_en, "Test")
                self.assertEqual((parent.text(0), row.text(0)), ("第一组", "测试"))
                self.assertEqual(window.pin_button.toolTip(), "置顶进程列表")
                window.language_button.click()
                self.assertEqual(window.tree.headerItem().text(2), "State")

                item = window.manager.items[0]
                group = window.manager.groups[1]
                window._move_row(item, group, QAbstractItemView.DropIndicatorPosition.OnItem)
                self.assertIs(window.manager.group_for(item), group)
                workflow = ProcessEditor(window, workflow=True)
                workflow.name.setText("Sequence")
                workflow.available.itemDoubleClicked.emit(workflow.available.item(1))
                workflow.toggle.click()
                self.assertIn("echo test", workflow.text.toPlainText())
                workflow.toggle.click()
                self.assertEqual(workflow.steps.item(0).text(), "[Test]()")
                workflow._save()
                self.assertTrue(workflow.result.workflow)
                workflow.deleteLater()

                window.tree.setCurrentItem(window.rows[id(item)])
                window.pin_button.click()
                self.assertTrue(window.pinned.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                self.assertFalse(window.isVisible())
                self.assertTrue(window.terminal_button.isVisible())
                window.terminal_button.click()
                self.assertIsNotNone(window.terminal)
                window.terminal.close()
                self.assertIsNone(window.terminal)
                window.pinned.close()
                self.assertTrue(window.isVisible())
                self.assertTrue(window.add_actions.isVisible())
            finally:
                window.close()
                window.deleteLater()

    def test_pixel_scroll_and_shared_process_lifecycle(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QAbstractItemView, QMessageBox
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "APPDATA": directory, "XDG_CONFIG_HOME": directory,
        }), patch("app.prune_registry"), patch("app.register_process"), patch("app.unregister_process"):
            root = Path(directory)
            path = root / "processes.json"
            command = ("echo 12345\n" if sys.platform == "win32" else "printf '12345\\n'\n")
            command += f'"{sys.executable}" -u -c "import time; time.sleep(30)"'
            source = json.dumps({"root_dir": str(root), "groups": [{"name": "Test", "processes": [
                {"name": f"Process {index}", "command": command} for index in range(60)
            ]}]})
            path.write_text(source, encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                scroll = window.tree.verticalScrollBar()
                self.assertTrue(scroll.isVisible())
                self.assertEqual(window.tree.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
                wheel = QWheelEvent(QPointF(20, 20), QPointF(20, 20), QPoint(0, -7), QPoint(),
                                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                    Qt.ScrollPhase.ScrollUpdate, False)
                self.application.sendEvent(window.tree.viewport(), wheel)
                self.assertEqual(scroll.value(), 7)
                row = window.tree.topLevelItem(0).child(0)
                window.tree.setCurrentItem(row)
                window.start_button.click()
                process = window.manager.items[0]
                self.assertTrue(process.running)
                deadline = time.monotonic() + 8
                while "12345" not in window.log.toPlainText() and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(.02)
                self.assertIn("12345", window.log.toPlainText())
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    self.assertTrue(window.close())
                self.assertFalse(process.running)
                self.assertEqual(path.read_text(encoding="utf-8"), source)
            finally:
                window.manager.stop_all_and_wait()
                window.deleteLater()

    def test_hold_shows_ring_then_restarts_without_click(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            path = Path(directory) / "processes.json"
            path.write_text(json.dumps({"processes": [{"name": "Test", "command": "echo test"}]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                window.tree.setCurrentItem(window.tree.topLevelItem(0).child(0))
                button = window.start_button
                left = Qt.MouseButton.LeftButton
                with patch.object(window.manager, "start") as start, patch.object(window.manager, "stop") as stop:
                    QTest.mousePress(button, left)
                    window._hold_started -= .4
                    window._update_hold()
                    self.assertGreater(button.progress, 0)
                    self.assertLess(button.progress, 1)
                    self.assertFalse(button.grab().isNull())
                    stop.assert_not_called()
                    QTest.mouseRelease(button, left)
                    self.assertIsNone(button.progress)
                    start.assert_called_once()
                    start.reset_mock()

                    QTest.mousePress(button, left)
                    window._hold_started -= .9
                    window._update_hold()
                    self.assertEqual(button.progress, 1)
                    self.assertEqual(button.text(), "重启")
                    window._toggle_language()
                    self.assertEqual(button.text(), "Restart")
                    window._tick()
                    start.assert_not_called()
                    stop.assert_not_called()
                    QTest.mouseRelease(button, left)
                    stop.assert_called_once()
                    start.assert_not_called()
                    window._restart_ready()
                    start.assert_called_once()
            finally:
                window.close()
                window.deleteLater()

    def test_double_click_renames_group_but_blocks_ungrouped(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLineEdit
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "First", "name_zh": "第一组", "name_en": "First", "processes": [
                    {"name": "Alpha", "command": "echo a"}]},
                {"name": "无分组", "locked": True, "processes": []},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                group_row = window.tree.topLevelItem(0)
                ungrouped_row = window.tree.topLevelItem(1)
                self.assertTrue(bool(group_row.flags() & Qt.ItemFlag.ItemIsEditable))
                self.assertFalse(bool(ungrouped_row.flags() & Qt.ItemFlag.ItemIsEditable))
                self.assertFalse(window.tree.expandsOnDoubleClick())

                # Double-click on regular group opens inline editor without collapsing it.
                self.assertTrue(group_row.isExpanded())
                window.tree.itemDoubleClicked.emit(group_row, 0)
                self.application.processEvents()
                editor = window.tree.findChild(QLineEdit)
                self.assertIsNotNone(editor)
                self.assertTrue(group_row.isExpanded())
                editor.setText("新 分组名")
                QTest.keyClick(editor, Qt.Key.Key_Return)
                self.application.processEvents()

                self.assertEqual(group_row.text(0), "新 分组名")
                self.assertEqual(window.manager.groups[0].name_zh, "新 分组名")
                self.assertEqual(window.manager.groups[0].name_en, "First")
                saved = json.loads(path.read_text(encoding="utf-8"))["groups"][0]
                self.assertEqual((saved["name_zh"], saved["name_en"]), ("新 分组名", "First"))

                # Blank input restores previous group name.
                window.tree.itemDoubleClicked.emit(group_row, 0)
                self.application.processEvents()
                editor = window.tree.findChild(QLineEdit)
                self.assertIsNotNone(editor)
                editor.setText("   ")
                QTest.keyClick(editor, Qt.Key.Key_Return)
                self.application.processEvents()
                self.assertEqual(group_row.text(0), "新 分组名")

                # Switching language preserves renamed Chinese title and allows English rename.
                window.language_button.click()
                self.application.processEvents()
                self.assertEqual(group_row.text(0), "First")
                self.assertEqual(ungrouped_row.text(0), "Ungrouped")
                window.tree.itemDoubleClicked.emit(group_row, 0)
                self.application.processEvents()
                editor = window.tree.findChild(QLineEdit)
                self.assertIsNotNone(editor)
                editor.setText("Renamed Group")
                QTest.keyClick(editor, Qt.Key.Key_Return)
                self.application.processEvents()
                self.assertEqual(window.manager.groups[0].name_en, "Renamed Group")
                self.assertEqual(window.manager.groups[0].name_zh, "新 分组名")

                # Double-clicking Ungrouped (无分组) must not open an editor or rename it.
                window.tree.itemDoubleClicked.emit(ungrouped_row, 0)
                self.application.processEvents()
                self.assertIsNone(window.tree.findChild(QLineEdit))
                self.assertEqual(ungrouped_row.text(0), "Ungrouped")
                window.language_button.click()
                self.application.processEvents()
                window.tree.itemDoubleClicked.emit(ungrouped_row, 0)
                self.application.processEvents()
                self.assertIsNone(window.tree.findChild(QLineEdit))
                self.assertEqual(ungrouped_row.text(0), "无分组")
            finally:
                window.close()
                window.deleteLater()

    def test_drag_reorders_rows_and_moves_processes_into_groups(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from PySide6.QtWidgets import QAbstractItemView
        from qt_app import QtConsole

        above = QAbstractItemView.DropIndicatorPosition.AboveItem
        below = QAbstractItemView.DropIndicatorPosition.BelowItem
        on_item = QAbstractItemView.DropIndicatorPosition.OnItem
        on_viewport = QAbstractItemView.DropIndicatorPosition.OnViewport

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "P2", "command": "echo 2"},
                    {"name": "P3", "command": "echo 3"},
                ]},
                {"name": "G2", "processes": []},
                {"name": "无分组", "locked": True, "processes": [
                    {"name": "P4", "command": "echo 4"},
                ]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                g1, g2, ungrouped = window.manager.groups
                p1, p2, p3 = g1.items
                (p4,) = ungrouped.items

                # Process rows accept dragging without nesting drops inside processes.
                self.assertTrue(bool(window.rows[id(p1)].flags() & Qt.ItemFlag.ItemIsDragEnabled))
                self.assertFalse(bool(window.rows[id(p1)].flags() & Qt.ItemFlag.ItemIsDropEnabled))
                self.assertTrue(bool(window.group_rows[id(g2)].flags() & Qt.ItemFlag.ItemIsDropEnabled))

                # Reorder within the same group (below & above).
                self.assertTrue(window._move_row(p1, p2, below))
                self.assertEqual(g1.items, [p2, p1, p3])
                self.assertTrue(window._move_row(p3, p2, above))
                self.assertEqual(g1.items, [p3, p2, p1])

                # Drag process onto an empty group to join it.
                self.assertTrue(window._move_row(p1, g2, on_item))
                self.assertEqual(g1.items, [p3, p2])
                self.assertEqual(g2.items, [p1])

                # Drag process below group header inserts at top of that group.
                self.assertTrue(window._move_row(p2, g2, below))
                self.assertEqual(g2.items, [p2, p1])

                # Drag process above group header appends to previous group.
                self.assertTrue(window._move_row(p4, g2, above))
                self.assertEqual(g1.items, [p3, p4])
                self.assertEqual(ungrouped.items, [])

                # Drag process onto viewport appends to last group (无分组).
                self.assertTrue(window._move_row(p4, None, on_viewport))
                self.assertEqual(ungrouped.items, [p4])

                # Drag multiple selected processes into another group preserving order.
                self.assertTrue(window._move_row([p2, p1], g1, on_item))
                self.assertEqual(g1.items, [p3, p2, p1])
                self.assertEqual(g2.items, [])

                # Reorder groups.
                self.assertTrue(window._move_row(g2, g1, above))
                self.assertEqual(window.manager.groups, [g2, g1, ungrouped])
                self.assertTrue(window._move_row(g2, g1, below))
                self.assertEqual(window.manager.groups, [g1, g2, ungrouped])

                # Real ProcessTree.dropEvent moves item into target group and prevents Qt removal.
                window.tree.setCurrentItem(window.rows[id(p1)])
                target_rect = window.tree.visualItemRect(window.group_rows[id(g2)])
                event = QDropEvent(
                    QPointF(target_rect.center()),
                    Qt.DropAction.MoveAction,
                    QMimeData(),
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                with patch.object(event, "source", return_value=window.tree), \
                        patch.object(window.tree, "dropIndicatorPosition", return_value=on_item):
                    window.tree.dropEvent(event)
                self.assertTrue(event.isAccepted())
                self.assertEqual(event.dropAction(), Qt.DropAction.IgnoreAction)
                self.assertEqual(g2.items, [p1])

                saved = json.loads(path.read_text(encoding="utf-8"))["groups"]
                self.assertEqual([g["name"] for g in saved], ["G1", "G2", "无分组"])
                self.assertEqual([p["name"] for p in saved[1]["processes"]], ["P1"])
            finally:
                window.close()
                window.deleteLater()

    def test_add_process_workflow_and_group_insert_near_selection(self):
        from PySide6.QtWidgets import QDialog, QLineEdit
        from legacy.tk_app import ProcessSpec
        from qt_app import QtConsole

        class FakeEditor:
            next_result = None

            def __init__(self, _parent, _spec=None, workflow=False):
                self.workflow = workflow
                self.result = FakeEditor.next_result

            def exec(self):
                return QDialog.DialogCode.Accepted

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"), \
                patch("qt_app.ProcessEditor", FakeEditor):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "P2", "command": "echo 2"},
                ]},
                {"name": "G2", "expanded": False, "processes": [
                    {"name": "P3", "command": "echo 3"},
                ]},
                {"name": "无分组", "locked": True, "processes": []},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                g1, g2, ungrouped = window.manager.groups
                p1, p2 = g1.items
                (p3,) = g2.items

                # 1. Selecting a process inserts new process right after it and selects the new item.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(p1)])
                FakeEditor.next_result = ProcessSpec(name="P1B", command="echo 1b")
                window._add(workflow=False)
                self.assertEqual([item.spec.name for item in g1.items], ["P1", "P1B", "P2"])
                p1b = g1.items[1]
                self.assertIs(window.tree.currentItem(), window.rows[id(p1b)])

                # 2. Selecting a process inserts new workflow right after it.
                FakeEditor.next_result = ProcessSpec(name="WF1", command="@P1", workflow=True)
                window._add(workflow=True)
                self.assertEqual([item.spec.name for item in g1.items], ["P1", "P1B", "WF1", "P2"])
                wf1 = g1.items[2]
                self.assertIs(window.tree.currentItem(), window.rows[id(wf1)])

                # 3. Selecting a collapsed group appends to that group and expands it.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(g2)])
                FakeEditor.next_result = ProcessSpec(name="P4", command="echo 4")
                window._add(workflow=False)
                self.assertEqual([item.spec.name for item in g2.items], ["P3", "P4"])
                self.assertTrue(g2.expanded)

                # 4. No selection appends new process to default first group.
                window.tree.clearSelection()
                FakeEditor.next_result = ProcessSpec(name="P_TAIL", command="echo tail")
                window._add(workflow=False)
                self.assertEqual(g1.items[-1].spec.name, "P_TAIL")

                # 5. Selecting a process inserts new group right after its group and begins rename.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(p1)])
                window._add_group()
                self.application.processEvents()
                new_group_label = window.tr_key("new_group")
                self.assertEqual([g.name for g in window.manager.groups], ["G1", new_group_label, "G2", "无分组"])
                new_group_1 = window.manager.groups[1]
                self.assertIs(window.tree.currentItem(), window.group_rows[id(new_group_1)])
                self.assertIsNotNone(window.tree.findChild(QLineEdit))

                # 6. Selecting a group inserts new group right after that group.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(g2)])
                window._add_group()
                self.application.processEvents()
                self.assertEqual(
                    [g.name for g in window.manager.groups],
                    ["G1", new_group_label, "G2", new_group_label, "无分组"],
                )

                # 7. No selection appends new group to the end.
                window.tree.clearSelection()
                window._add_group()
                self.application.processEvents()
                self.assertEqual(
                    [g.name for g in window.manager.groups],
                    ["G1", new_group_label, "G2", new_group_label, "无分组", new_group_label],
                )
            finally:
                window.close()
                window.deleteLater()

    def test_import_config_loads_without_overwriting_source_and_validates(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            config_path = root / "processes.json"
            config_path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "Original", "processes": [{"name": "OldProc", "command": "echo old"}]},
            ]}), encoding="utf-8")

            imported_root = root / "imported_root"
            imported_root.mkdir()
            import_src = root / "external.json"
            import_payload = json.dumps({"root_dir": str(imported_root), "groups": [
                {"name": "ImportedGroup", "processes": [
                    {"name": "NewProc", "command": "echo new"},
                ]},
            ]}, ensure_ascii=False)
            import_src.write_text(import_payload, encoding="utf-8")

            bad_src = root / "bad.json"
            bad_payload = "{not valid json"
            bad_src.write_text(bad_payload, encoding="utf-8")

            window = QtConsole(config_path)
            try:
                window.show()
                self.application.processEvents()

                # Invalid import must show error and leave both files and memory untouched.
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bad_src), "JSON (*.json)")), \
                        patch.object(QMessageBox, "critical") as critical:
                    window._import_config()
                    critical.assert_called_once()
                self.assertEqual(bad_src.read_text(encoding="utf-8"), bad_payload)
                self.assertEqual([item.spec.name for item in window.manager.items], ["OldProc"])

                # Valid import must load new groups/root_dir, save to config_path, and never overwrite import_src.
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(import_src), "JSON (*.json)")):
                    window._import_config()
                self.assertEqual(import_src.read_text(encoding="utf-8"), import_payload)
                self.assertEqual(window.config_path, config_path)
                self.assertEqual(window.root_dir, imported_root)
                self.assertEqual(window.root_label.text(), str(imported_root))
                self.assertEqual([item.spec.name for item in window.manager.items], ["NewProc"])
                saved = json.loads(config_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["groups"][0]["name"], "ImportedGroup")
                self.assertEqual(saved["groups"][0]["processes"][0]["name"], "NewProc")
            finally:
                window.close()
                window.deleteLater()

    def test_pinned_window_hosts_full_process_panel_and_restores_on_unpin(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [{"name": "P1", "command": "echo 1"}]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                window.pin_button.click()
                self.application.processEvents()
                self.assertIsNotNone(window.pinned)
                self.assertTrue(window.pinned.isVisible())
                self.assertIs(window.process_panel.parent(), window.pinned)
                self.assertTrue(window.tree.isVisible())
                self.assertTrue(window.start_button.isVisible())
                self.assertTrue(window.terminal_button.isVisible())
                self.assertFalse(window.add_actions.isVisible())
                self.assertIs(window.dialog_parent(), window.pinned)

                window.tree.setCurrentItem(window.rows[id(window.manager.items[0])])
                window.terminal_button.click()
                panel = window.terminal
                self.assertIs(panel.parentWidget(), window.pinned)
                self.assertFalse(panel.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))
                panel.windowHandle().close()
                self.application.processEvents()
                self.assertIsNone(window.terminal)
                self.assertTrue(window.pinned.isVisible())
                window.manager.items[0].lines.append('after close')
                window.terminal_button.click()
                self.assertEqual(window.terminal.toPlainText(), 'after close')
                window.terminal.activateWindow()
                self.application.processEvents()
                QTest.keyClick(window.terminal, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
                self.assertIsNone(window.terminal)
                self.assertTrue(window.pinned.isVisible())

                # Clicking pin_button again inside pinned window unpins back to main window.
                window.pin_button.click()
                self.application.processEvents()
                self.assertTrue(window.isVisible())
                self.assertFalse(window.pinned.isVisible())
                self.assertIs(window.process_panel.parent(), window._split)
                self.assertTrue(window.add_actions.isVisible())
                self.assertFalse(window.terminal_button.isVisible())
                self.assertIs(window.dialog_parent(), window)
            finally:
                window.close()
                window.deleteLater()

    def test_process_pointer_gestures(self):
        from unittest.mock import MagicMock
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'processes.json'
            path.write_text(json.dumps({'root_dir': directory, 'groups': [{'name': 'G', 'processes': [
                {'name': 'P', 'command': 'echo test'}]}]}))
            window = QtConsole(path)
            item, = window.manager.items
            try:
                window.show()
                tree = window.tree
                tree.expandAll()
                self.application.processEvents()
                row = window.rows[id(item)]
                pos = QPoint(tree.columnWidth(0) // 2, tree.visualItemRect(row).center().y())
                left = Qt.MouseButton.LeftButton
                view = tree.viewport()
                item.process = MagicMock(pid=1234)
                item.process.poll.return_value = None
                with patch.object(window.window_controller, 'set_visible') as visible, \
                     patch.object(window.manager, 'start') as start, patch.object(window.manager, 'stop') as stop:
                    QTest.mousePress(view, left, pos=pos)
                    window._refresh_status()
                    dest = pos + QPoint(30, 0)
                    QTest.mouseMove(view, dest)
                    QTest.mouseRelease(view, left, pos=dest)
                    visible.assert_not_called()
                    QTest.mousePress(view, left, pos=pos)
                    visible.assert_not_called()
                    QTest.mouseRelease(view, left, pos=pos)
                    visible.assert_any_call(item, True, focus=True)
                    QTest.mouseDClick(view, left, pos=pos)
                    QTest.mouseRelease(view, left, pos=pos)
                    self.assertTrue(row.font(2).bold())
                    self.assertEqual(row.text(2), window.tr_key('running'))
                    QTest.qWait(400)
                    self.assertFalse(row.font(2).bold())
                    stop.assert_not_called()
                    start.assert_not_called()
                    item.process = None
                    QTest.mouseDClick(view, left, pos=pos)
                    QTest.mouseRelease(view, left, pos=pos)
                    start.assert_called_once_with(item)
            finally:
                item.process = None
                window.close()
                window.deleteLater()

    def test_gui_visibility_controller_syncs_on_selection_and_toggle(self):
        from unittest.mock import MagicMock
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "P2", "command": "echo 2"},
                ]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                p1, p2 = window.manager.items
                fake_proc = MagicMock()
                fake_proc.poll.return_value = None
                fake_proc.pid = 4321
                p1.process = fake_proc
                p2.process = fake_proc

                with patch.object(window.window_controller, "set_visible") as set_visible:
                    window.tree.clearSelection()
                    window.tree.setCurrentItem(window.rows[id(p1)])
                    self.application.processEvents()
                    self.assertTrue(window.gui_button.isEnabled())
                    set_visible.assert_any_call(p1, True, focus=True)
                    set_visible.assert_any_call(p2, False, focus=False)

                    # Cycle p1: auto -> show -> hide
                    set_visible.reset_mock()
                    window._toggle_gui()
                    self.assertEqual(p1.gui_mode, "show")
                    self.assertEqual(window.rows[id(p1)].text(1), "▣")
                    set_visible.assert_any_call(p1, True, focus=True)

                    set_visible.reset_mock()
                    window._toggle_gui()
                    self.assertEqual(p1.gui_mode, "hide")
                    self.assertEqual(window.rows[id(p1)].text(1), "▢")
                    set_visible.assert_any_call(p1, False, focus=False)
            finally:
                p1.process = None
                p2.process = None
                window.close()
                window.deleteLater()

    def test_edit_routes_workflow_and_enforces_readonly_for_running_process(self):
        from unittest.mock import MagicMock
        from PySide6.QtWidgets import QDialog
        from qt_app import QtConsole
        from qt_dialogs import ProcessEditor

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "WF1", "command": "[P1]()", "workflow": True},
                ]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                p1, wf1 = window.manager.items
                captured = []

                class SpyEditor:
                    def __init__(self, console, initial=None, *, workflow=False, readonly=False):
                        captured.append((initial, workflow, readonly))
                        self.result = None

                    def exec(self):
                        return QDialog.DialogCode.Rejected

                with patch("qt_app.ProcessEditor", SpyEditor):
                    window.tree.clearSelection()
                    window.tree.setCurrentItem(window.rows[id(wf1)])
                    window._edit()
                    self.assertEqual(captured[-1], (wf1.spec, True, False))

                    # Running process must open readonly and edit_button shows configure label.
                    fake_proc = MagicMock()
                    fake_proc.poll.return_value = None
                    fake_proc.pid = 9999
                    p1.process = fake_proc
                    window.tree.clearSelection()
                    window.tree.setCurrentItem(window.rows[id(p1)])
                    window._refresh_status()
                    self.assertEqual(window.edit_button.text(), window.tr_key("configure"))
                    window._edit()
                    self.assertEqual(captured[-1], (p1.spec, False, True))

                # Real ProcessEditor in workflow+readonly mode must block modifications.
                ro_wf = ProcessEditor(window, wf1.spec, workflow=True, readonly=True)
                self.assertFalse(ro_wf.available.isEnabled())
                self.assertFalse(ro_wf.remove.isEnabled())
                ro_wf._save()
                self.assertIsNone(ro_wf.result)
                ro_wf.deleteLater()
            finally:
                p1.process = None
                window.close()
                window.deleteLater()

    def test_remove_confirms_processes_blocks_running_and_handles_groups(self):
        from unittest.mock import MagicMock
        from PySide6.QtWidgets import QMessageBox
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "P2", "command": "echo 2"},
                ]},
                {"name": "G2", "processes": [{"name": "P3", "command": "echo 3"}]},
                {"name": "EmptyG", "processes": []},
                {"name": "无分组", "locked": True, "processes": []},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                g1, g2, empty_g, ungrouped = window.manager.groups
                p1, p2 = g1.items

                # 1. Process removal cancelled on No.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(p1)])
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask:
                    window._remove()
                    ask.assert_called_once()
                self.assertIn(p1, g1.items)

                # 2. Running process cannot be removed.
                fake_proc = MagicMock()
                fake_proc.poll.return_value = None
                fake_proc.pid = 7777
                p1.process = fake_proc
                with patch.object(QMessageBox, "question") as ask:
                    window._remove()
                    ask.assert_not_called()
                self.assertIn(p1, g1.items)

                # 3. Group containing running process warns and blocks removal.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(g1)])
                with patch.object(QMessageBox, "warning") as warn:
                    window._remove()
                    warn.assert_called_once()
                self.assertIn(g1, window.manager.groups)
                p1.process = None

                # 4. Deleting a process with Yes removes it.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(p1)])
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window._remove()
                self.assertNotIn(p1, g1.items)

                # 5. Disbanding G1 ("release") moves P2 to 无分组 and deletes G1.
                class FakeGroupRemoveDialog:
                    next_result = "release"

                    def __init__(self, _console, _count):
                        self.result = FakeGroupRemoveDialog.next_result

                    def exec(self):
                        return 1

                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(g1)])
                with patch("qt_app.GroupRemoveDialog", FakeGroupRemoveDialog):
                    window._remove()
                self.assertNotIn(g1, window.manager.groups)
                self.assertIn(p2, ungrouped.items)

                # 6. Deleting G2 ("delete") removes both G2 and P3.
                FakeGroupRemoveDialog.next_result = "delete"
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(g2)])
                with patch("qt_app.GroupRemoveDialog", FakeGroupRemoveDialog):
                    window._remove()
                self.assertNotIn(g2, window.manager.groups)
                self.assertNotIn("P3", [item.spec.name for item in window.manager.items])

                # 7. Empty group can be deleted; locked 无分组 cannot.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(empty_g)])
                with patch("qt_app.GroupRemoveDialog", FakeGroupRemoveDialog):
                    window._remove()
                self.assertNotIn(empty_g, window.manager.groups)

                window.tree.clearSelection()
                window.tree.setCurrentItem(window.group_rows[id(ungrouped)])
                with patch("qt_app.GroupRemoveDialog", FakeGroupRemoveDialog):
                    window._remove()
                self.assertIn(ungrouped, window.manager.groups)
            finally:
                p1.process = None
                window.close()
                window.deleteLater()

    def test_add_edit_validation_lsl_scan_and_workflow_arg_validation(self):
        from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox
        from legacy.tk_app import ProcessSpec
        from qt_app import QtConsole
        from qt_dialogs import ProcessEditor

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [
                    {"name": "P1", "command": "echo 1"},
                    {"name": "WF1", "command": "[P1]()", "workflow": True},
                ]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                p1, wf1 = window.manager.groups[0].items

                # 1. Adding duplicate process name is blocked.
                class FakeEditor:
                    next_result = None

                    def __init__(self, _console, _initial=None, *, workflow=False, readonly=False):
                        self.result = FakeEditor.next_result

                    def exec(self):
                        return int(QDialog.DialogCode.Accepted)

                FakeEditor.next_result = ProcessSpec("P1", "echo dup")
                with patch("qt_app.ProcessEditor", FakeEditor), patch.object(QMessageBox, "critical") as crit:
                    window._add()
                    crit.assert_called_once()
                self.assertEqual(len(window.manager.items), 2)

                # 2. Adding a workflow with macro cycle / missing ref is blocked.
                FakeEditor.next_result = ProcessSpec("WF2", "[Missing]()", workflow=True)
                with patch("qt_app.ProcessEditor", FakeEditor), patch.object(QMessageBox, "critical") as crit:
                    window._add(workflow=True)
                    crit.assert_called_once()
                self.assertEqual(len(window.manager.items), 2)

                # 3. Adding and editing normal process rescans LSL streams.
                FakeEditor.next_result = ProcessSpec("P2", "python stream.py")
                with patch("qt_app.ProcessEditor", FakeEditor), patch(
                    "qt_app.scan_lsl_streams", return_value=[{"name": "EEG", "type": "EEG"}]
                ) as scan:
                    window._add()
                    scan.assert_called_once_with("python stream.py", root)
                p2 = next(item for item in window.manager.items if item.spec.name == "P2")
                self.assertEqual(p2.spec.lsl_streams, [{"name": "EEG", "type": "EEG"}])

                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(p2)])
                FakeEditor.next_result = ProcessSpec("P2", "python stream_v2.py")
                with patch("qt_app.ProcessEditor", FakeEditor), patch(
                    "qt_app.scan_lsl_streams", return_value=[{"name": "EMG", "type": "EMG"}]
                ) as scan:
                    window._edit()
                    scan.assert_called_once_with("python stream_v2.py", root)
                self.assertEqual(p2.spec.lsl_streams, [{"name": "EMG", "type": "EMG"}])

                # 4. Editing workflow to create cycle is blocked.
                window.tree.clearSelection()
                window.tree.setCurrentItem(window.rows[id(wf1)])
                FakeEditor.next_result = ProcessSpec("WF1", "[WF1]()", workflow=True)
                with patch("qt_app.ProcessEditor", FakeEditor), patch.object(QMessageBox, "critical") as crit:
                    window._edit()
                    crit.assert_called_once()
                self.assertEqual(wf1.spec.command, "[P1]()")

                # 5. ProcessEditor._edit_args validates sleep duration and macro arguments.
                editor = ProcessEditor(window, wf1.spec, workflow=True, readonly=False)
                editor.steps.addItem("[sleep](1s)")
                sleep_row = editor.steps.item(editor.steps.count() - 1)
                with patch.object(QInputDialog, "getText", return_value=("bad-duration", True)), patch.object(
                    QMessageBox, "warning"
                ) as warn:
                    editor._edit_args(sleep_row)
                    warn.assert_called_once()
                self.assertEqual(sleep_row.text(), "[sleep](1s)")

                with patch.object(QInputDialog, "getText", return_value=("2.5s", True)):
                    editor._edit_args(sleep_row)
                self.assertEqual(sleep_row.text(), "[sleep](2.5s)")

                ref_row = editor.steps.item(0)
                with patch.object(QInputDialog, "getText", return_value=("bad_token", True)), patch.object(
                    QMessageBox, "warning"
                ) as warn:
                    editor._edit_args(ref_row)
                    warn.assert_called_once()
                self.assertEqual(ref_row.text(), "[P1]()")

                with patch.object(QInputDialog, "getText", return_value=("--port 8080", True)):
                    editor._edit_args(ref_row)
                self.assertEqual(ref_row.text(), "[P1](--port 8080)")
                editor.deleteLater()
            finally:
                window.close()
                window.deleteLater()

    def test_ansi_log_live_terminal_choose_uv_delete_shortcut_and_close_status(self):
        from unittest.mock import MagicMock
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QCloseEvent, QColor, QKeyEvent
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from qt_app import QtConsole

        with tempfile.TemporaryDirectory() as directory, patch("app.prune_registry"):
            root = Path(directory)
            path = root / "processes.json"
            path.write_text(json.dumps({"root_dir": str(root), "groups": [
                {"name": "G1", "processes": [{"name": "P1", "command": "echo 1"}]},
            ]}), encoding="utf-8")
            window = QtConsole(path)
            try:
                window.show()
                self.application.processEvents()
                p1 = window.manager.groups[0].items[0]
                window.tree.setCurrentItem(window.rows[id(p1)])
                self.application.processEvents()

                # 1. ANSI color rendering in main log & detached terminal with live updates.
                p1.lines.append("\x1b[31mERR\x1b[0m ok")
                window._render_log()
                self.assertEqual(window.log.toPlainText(), "ERR ok")
                cursor = window.log.textCursor()
                cursor.setPosition(1)
                self.assertEqual(cursor.charFormat().foreground().color(), QColor("#c0392b"))

                window._toggle_terminal()
                self.assertIsNotNone(window.terminal)
                self.assertEqual(window.terminal.toPlainText(), "ERR ok")
                p1.lines.append("\x1b[32mLIVE\x1b[0m")
                window._manager_event("line", p1, "\x1b[32mLIVE\x1b[0m")
                window._tick()
                self.assertEqual(window.terminal.toPlainText(), "ERR ok\nLIVE")
                term_cursor = window.terminal.textCursor()
                term_cursor.setPosition(len("ERR ok\n") + 1)
                self.assertEqual(term_cursor.charFormat().foreground().color(), QColor("#20854a"))

                # 2. _choose_uv updates uv_path and status.
                fake_uv = str(root / "uv.exe")
                with patch.object(QFileDialog, "getOpenFileName", return_value=(fake_uv, "")):
                    chosen = window._choose_uv()
                self.assertEqual(chosen, fake_uv)
                self.assertEqual(window.uv_path, Path(fake_uv))
                self.assertIn("uv", window.status.text())

                # 3. Delete key in ProcessTree triggers _remove().
                with patch.object(window, "_remove") as remove_mock:
                    event = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
                    window.tree.keyPressEvent(event)
                    remove_mock.assert_called_once()

                # 4. closeEvent updates window.status instead of creating a native statusBar().
                fake_proc = MagicMock()
                fake_proc.poll.return_value = None
                fake_proc.pid = 4321
                p1.process = fake_proc
                close_event = QCloseEvent()
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), patch.object(
                    window.manager, "stop_all_and_wait", return_value=False
                ), patch.object(window, "statusBar") as status_bar:
                    window.closeEvent(close_event)
                    status_bar.assert_not_called()
                self.assertFalse(close_event.isAccepted())
                self.assertEqual(window.status.text(), window.tr_key("stopping"))
            finally:
                p1.process = None
                window.close()
                window.deleteLater()

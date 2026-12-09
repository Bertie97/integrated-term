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

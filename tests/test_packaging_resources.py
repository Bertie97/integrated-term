"""Exercise dialogs using only assets declared by each frozen-app spec."""

import ast
import pathlib
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

import app
import branding
import dialog_theme


PROJECT = pathlib.Path(__file__).resolve().parents[1]


def collect_assets(target, destination):
    spec = PROJECT / "packaging" / target / "integrated-term.spec"
    tree = ast.parse(spec.read_text(encoding="utf-8"))
    analysis = next(node for node in ast.walk(tree)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "Analysis")
    data_node = next(keyword.value for keyword in analysis.keywords if keyword.arg == "datas")
    entries = eval(compile(ast.Expression(data_node), str(spec), "eval"),
                   {"__builtins__": {}, "str": str, "project": PROJECT})
    for source, relative in entries:
        source = pathlib.Path(source)
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target_dir, dirs_exist_ok=True)
        else:
            shutil.copy2(source, target_dir / source.name)


class PackagingResourceTests(unittest.TestCase):
    def test_all_platforms_include_runtime_asset_tree(self):
        required = {path.relative_to(PROJECT) for path in (PROJECT / "assets").rglob("*")
                    if path.is_file()}
        for target in ("macos", "windows", "linux"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                bundle = pathlib.Path(directory)
                collect_assets(target, bundle)
                missing = sorted(str(path) for path in required if not (bundle / path).is_file())
                self.assertEqual(missing, [], f"{target} bundle omits runtime assets")

    def test_edit_and_confirmation_render_from_packaged_assets(self):
        for target in ("macos", "windows", "linux"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                bundle = pathlib.Path(directory)
                collect_assets(target, bundle)
                try:
                    root = tk.Tk()
                except tk.TclError as exc:
                    self.skipTest(f"Tk display unavailable: {exc}")
                errors = []
                root.report_callback_exception = lambda exc, value, tb: errors.append(value)
                try:
                    root.update()
                    with patch.object(dialog_theme, "__file__", str(bundle / "dialog_theme.py")), \
                         patch.object(branding, "MARK_PATH", bundle / "assets" / "active-intelligence-mark@2x.png"):
                        editor = app.ProcessDialog(root, app.ProcessSpec("test", "echo test"))
                        root.update()
                        self.assertEqual(errors, [])
                        self.assertTrue(editor.winfo_ismapped())
                        editor.destroy()
                        observed = []

                        def cancel_confirmation():
                            dialogs = [child for child in root.winfo_children()
                                       if isinstance(child, tk.Toplevel)]
                            observed.extend(dialogs)
                            for window in dialogs:
                                self.assertTrue(window.winfo_ismapped())
                                window.event_generate("<Escape>")

                        root.after(100, cancel_confirmation)
                        self.assertFalse(dialog_theme.messagebox.askyesno("Exit", "Stop test process?", parent=root))
                        self.assertEqual(len(observed), 1)
                        self.assertEqual(errors, [])
                        self.assertIsNone(root.grab_current())
                finally:
                    root.destroy()


if __name__ == "__main__":
    unittest.main()

# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

project = Path(SPECPATH).resolve().parent
icon = str(project / "assets" / "integrated-term-icon.ico") if sys.platform == "win32" else None
analysis = Analysis(
    [str(project / "app.py")], pathex=[str(project)],
    datas=[(str(project / "packaging" / "defaults" / "processes.json"), "packaging/defaults"), (str(project / "assets"), "assets")],
)
analysis.datas = [entry for entry in analysis.datas if not Path(entry[0]).name.startswith("._")]
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas, [],
          name="集成终端控制台", console=False, icon=icon, upx=False)

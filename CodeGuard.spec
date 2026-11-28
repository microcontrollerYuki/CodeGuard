# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from importlib.metadata import files
from PyInstaller.utils.hooks import collect_dynamic_libs


headers = Path(SPECPATH) / "codeguard" / "resources" / "clang"
if not (headers / "include" / "stdint.h").is_file():
    raise SystemExit("Run python tools/prepare_headers.py before packaging.")

license_file = next(item.locate() for item in files("libclang") if item.name == "LICENSE.TXT")
analysis = Analysis(
    ["CodeGuard.pyw"],
    binaries=collect_dynamic_libs("clang"),
    datas=[(str(headers), "codeguard/resources/clang"), (str(license_file), "licenses/libclang")],
)
archive = PYZ(analysis.pure)
exe = EXE(
    archive, analysis.scripts, analysis.binaries, analysis.datas, [],
    name="CodeGuard", console=False, upx=False,
)

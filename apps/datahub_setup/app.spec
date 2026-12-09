# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for OHPAL DataHUB Setup (``just build-datahub``, on Windows).

Output: apps/datahub_setup/dist/datahub-setup-v<version>/ holding
"OHPAL DataHUB Setup.exe" and its _internal folder; copy the folder to the AMPM
PC and run the .exe. No installer or release: a one-off tool.
"""
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

VERSION = re.search(r'__version__ = "([^"]+)"',
                    Path(SPECPATH, "src/datahub_setup/__init__.py").read_text()).group(1)  # noqa: F821
ICON = str(Path(SPECPATH, "src", "datahub_setup", "assets", "datahub-setup.ico"))  # noqa: F821

a = Analysis(  # noqa: F821
    ["src/datahub_setup/__main__.py"],
    # ohpal.* is a namespace package over the workspace's packages: listed
    # whole, as in AMPM Viewer's spec, or the frozen app misses ohpal.core.
    pathex=["src", "../../packages/ohpal_ampm/src", "../../packages/ohpal_core/src",
            "../../packages/ohpal_samples/src"],
    datas=[("src/datahub_setup/assets", "datahub_setup/assets")],
    hiddenimports=collect_submodules("ohpal") + ["PyQt6.QtSvg"],
    excludes=["vispy", "matplotlib", "tkinter"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="OHPAL DataHUB Setup",
    console=False, icon=ICON,
)
coll = COLLECT(exe, a.binaries, a.datas, name=f"datahub-setup-v{VERSION}")  # noqa: F821

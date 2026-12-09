# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for OHPAL DataHUB Setup (``just build-datahub``, on Windows).

Output: apps/datahub_setup/dist/datahub-setup-v<version>/ holding
"OHPAL DataHUB Setup.exe" and its _internal folder; copy the folder to the AMPM
PC and run the .exe. No installer or release: a one-off tool.
"""
import re
from pathlib import Path

VERSION = re.search(r'__version__ = "([^"]+)"',
                    Path(SPECPATH, "src/datahub_setup/__init__.py").read_text()).group(1)  # noqa: F821
ICON = str(Path(SPECPATH, "src", "datahub_setup", "assets", "datahub-setup.ico"))  # noqa: F821

# Only what the app imports. It uses ohpal.ampm.datahub, whose parts CSV check
# reads the CSV and the .dhxml with ohpal.ampm.parts and ohpal.core (polars and
# numpy); PyInstaller follows those imports itself. ohpal.ampm loads its
# pipeline only when used, so none of it comes along. (Listing every ohpal
# module, as AMPM Viewer's spec does, brought in SciPy, scikit-learn, trimesh,
# Shapely and the rest: 514 MB, see EXCLUDES.)
#
# Never needed, though reachable from what is: kept out so an optional import
# somewhere can't bring them back.
EXCLUDES = [
    # AMPM Viewer's analysis stack
    "scipy", "sklearn", "joblib", "threadpoolctl", "trimesh", "networkx",
    "shapely", "rtree", "matplotlib", "vispy",
    # spreadsheets (ohpal.samples), plotting and dataframe extras of polars
    "openpyxl", "et_xmlfile", "fastexcel", "xlsxwriter", "pyarrow", "pandas",
    "narwhals", "altair", "plotly", "hvplot", "great_tables",
    # development tools, in the environment but never run by the app
    "pytest", "_pytest", "pluggy", "iniconfig", "py", "pygments", "setuptools",
    "pkg_resources", "_distutils_hack", "IPython", "jinja2",
    # the rest of the workspace: of ohpal.ampm, the app uses datahub, parts and
    # setup_build (and ohpal.core); its __init__ names the others for editors
    "ohpal.samples", "ampm_viewer",
    *(f"ohpal.ampm.{m}" for m in (
        "batch", "cluster_cache", "clustering", "config", "correction", "datastore",
        "mask_cache", "masking", "parameters", "sampling", "stacked", "stats",
        "stl_stream", "template")),
    # unused parts of Python and Qt
    "tkinter", "unittest", "pydoc", "PyQt6.QtNetwork", "PyQt6.QtOpenGL",
    "PyQt6.QtPdf", "PyQt6.QtQml", "PyQt6.QtQuick",
]

a = Analysis(  # noqa: F821
    ["src/datahub_setup/__main__.py"],
    # ohpal.* is a namespace package over the workspace's packages: each
    # package's src folder is on the path, so ohpal.core is found too.
    pathex=["src", "../../packages/ohpal_ampm/src", "../../packages/ohpal_core/src"],
    datas=[("src/datahub_setup/assets", "datahub_setup/assets")],
    hiddenimports=["PyQt6.QtSvg"],
    excludes=EXCLUDES,
)
# Qt files the PyQt6 hook collects that a widgets app with no PDFs, no OpenGL and
# English text never loads: Qt's translations, the PDF image plugin and its
# library, and Windows' software OpenGL fallback (opengl32sw.dll, ~20 MB).
QT_UNUSED = ("PyQt6/Qt6/translations/", "imageformats/qpdf", "imageformats/libqpdf",
             "Qt6Pdf", "opengl32sw")


def _wanted(entry) -> bool:
    dest = entry[0].replace("\\", "/")
    return not any(part in dest for part in QT_UNUSED)


a.binaries = [b for b in a.binaries if _wanted(b)]
a.datas = [d for d in a.datas if _wanted(d)]

pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="OHPAL DataHUB Setup",
    console=False, icon=ICON,
)
coll = COLLECT(exe, a.binaries, a.datas, name=f"datahub-setup-v{VERSION}")  # noqa: F821

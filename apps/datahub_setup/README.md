# OHPAL DataHUB Setup

Where every build stands, from printing to ready for AMPM Viewer, and the file
work around Renishaw DataHUB: setting a build up (its JobRef, then the output
folder named `<JobRef>_<date>_<name>` with the build's `BuildStarted` file
copied in), the paths to paste into DataHUB Generator, the export's progress,
and the QuantAM parts CSV and STL.

A `.mtt` can be printed more than once, so each build is given its own JobRef
when it's set up (the `.mtt`'s JR is only the suggestion); from then on it's
read from the output folder's name. A JobRef used by two output folders is
flagged on both.

The design is `claude/datahub-setup-design.md` in the AMPM project. The build
logic (no Qt) is `ohpal.ampm.datahub`.

```
just datahub run       # run it
just datahub test      # its tests (a fake input and output root: tests/tree.py)
just datahub build     # on Windows: dist/datahub-setup-v<version>/OHPAL DataHUB Setup.exe
```

A one-off tool: no installer or release. Copy the built folder to the AMPM PC
and run the `.exe`. Settings (the two roots, where DataHUB Generator is
installed, how output folders are named, machine names) are shared by everyone
on the PC:
`%PROGRAMDATA%\OHPAL\DataHUB Setup\settings.json`.

**Open in AMPM Viewer** starts AMPM Viewer with the build's output folder on
its command line. Only AMPM Viewer 2.6.0 or later can open it, so that's all
it starts: it reads the program's version from its file properties and says
so instead of starting an older one (which would open with nothing loaded).
It uses the viewer installed for whoever is signed in (the viewer's setup
installs per user; there's no setting for it): `OHPAL AMPM Viewer.exe` in the
folder Windows lists it under, else in `%LOCALAPPDATA%\Programs\AMPM Viewer`.

The icon (`src/datahub_setup/assets/datahub-setup.ico`, also the `.exe`'s) is
drawn by `icon/make_icon.py` in AMPM Viewer's icon style: the viewer's layers
with a gear where its beam lands. Run it to redraw (it needs only PyQt6):
`uv run python apps/datahub_setup/icon/make_icon.py`. It writes the drawing as
SVG (one for 48 px up, and the 32 and 16 px sizes on their own pixel grids) and
packs the `.ico`.

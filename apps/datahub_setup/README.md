# OHPAL DataHUB Setup

Where every build stands, from printing to ready for AMPM Viewer, and the file
work around Renishaw DataHUB: the output folder (named by a fixed rule, with
the build's `BuildStarted` file copied in), the paths to paste into DataHUB
Generator, the export's progress, and the QuantAM parts CSV and STL.

The design is `claude/datahub-setup-design.md` in the AMPM project. The build
logic (no Qt) is `ohpal.ampm.datahub`.

```
just run-datahub       # run it
just test-datahub      # its tests (a fake input and output root: tests/tree.py)
just build-datahub     # on Windows: dist/datahub-setup-v<version>/OHPAL DataHUB Setup.exe
```

A one-off tool: no installer or release. Copy the built folder to the AMPM PC
and run the `.exe`. Settings (the two roots, where DataHUB and AMPM Viewer are
installed, machine names) are shared by everyone on the PC:
`%PROGRAMDATA%\OHPAL\DataHUB Setup\settings.json`.

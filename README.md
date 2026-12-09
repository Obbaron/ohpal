# OHP Analysis Library

**OHPAL** is a monorepo for a set of analysis libraries
published under the shared `ohpal` namespace, plus the applications and plugins built on
top of them.
Its first focus is **PBF-LB additive-manufacturing post-process monitoring**; plotting packet data and columnar statistics from Renishaw 500S AMPM system.

## Repository layout

```
ohpal/
├── apps/
│   └── ampm_viewer/          # PyQt6 GUI for exploring AMPM data
├── packages/                 # libraries under the `ohpal.*` namespace
│   ├── ohpal_ampm/           # AMPM analysis pipeline
│   └── ohpal_micrographs/    # Microscopy image analysis
├── plugins/                  # optional plugins under ohpal.plugins.*
├── docs/
├── scripts/
├── justfile                  # task runner (see "Tasks" below)
├── pyproject.toml            # uv workspace root (no [project])
└── uv.lock
```

This is a [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/): every
package and app is a member, they depend on each other locally via
`[tool.uv.sources] … = { workspace = true }` and share one `.venv`.

### The `ohpal` namespace

`ohpal` is a [PEP 420 native namespace package](https://peps.python.org/pep-0420/). It is
**not** owned by any single distribution. Rather each package contributes its own subtree
(`ohpal.ampm`, `ohpal.micrographs`, _etc._). The practical rule: there must be **no
`__init__.py` at the `ohpal/` level** in any package (nor `ohpal/plugins/`). Only the
leaf packages, _e.g._ `ohpal/ampm/__init__.py`, have one. A stray `ohpal/__init__.py`
collapses the namespace and breaks imports across packages. Use `just verify` to confirm namespaces resolve correctly.

## Requirements

- **Python 3.11, 64-bit**: distribution builds rely on the cp311 wheel ABI.
- **[uv](https://docs.astral.sh/uv/)** for dependency and environment management.
- **[just](https://just.systems/)** (optional) as the task runner — `uv tool install rust-just`.

## Quick start

```bash
# run at repo root
uv sync --all-packages        # create .venv and install every member (editable) + dev tools
uv run ampm-viewer          # launch the GUI
```

Or with the task runner:

```bash
just setup        # uv sync --all-packages
just verify       # smoke-test the install and the ohpal namespace
just viewer run   # launch AMPM Viewer
```

## Tasks

Run `just` to list them. The workspace's own are at the top level; each app's
are in a module, `just viewer <task>` and `just datahub <task>` (their
justfiles are in `apps/ampm_viewer` and `apps/datahub_setup`). Tasks can be
chained: `just clean viewer build`. Needs just 1.31 or later (modules).

| Task | What it does |
| ------ | -------------- |
| `setup` | sync the venv and install all workspace members (editable) |
| `verify` | smoke-test Python version, imports, and the `ohpal` namespace |
| `test` | the tests that need no build folder: the libraries (`ohpal_core`, `ohpal_samples`, `ohpal_ampm`) and DataHUB Setup |
| `test-all "C:\builds\JR299"` | `test`, then the viewer's GUI scenarios on a build folder (or set `AMPM_TEST_BUILD`) |
| `clean` | remove caches and both apps' build folders |
| `templates` | a samples-template workbook for every build under `data` (into `data/templates`; both can be named) |
| **AMPM Viewer** | |
| `viewer run` | launch it |
| `viewer test "C:\builds\JR299"` | its GUI scenarios on a build folder (see [apps/ampm_viewer/tests](apps/ampm_viewer/tests/README.md)) |
| `viewer build` | compile it from `apps/ampm_viewer/app.spec` (a folder: `OHPAL AMPM Viewer.exe` + `_internal`) |
| `viewer installer` | `viewer build`, then the installer: a setup .exe on Windows (Inno Setup 6.6+), a .dmg on macOS (see [apps/ampm_viewer](apps/ampm_viewer/README.md#building-the-app-and-its-installers)) |
| `viewer help-images <folder>` | the help articles' pictures from a folder of screenshots |
| `viewer release 2.2.0` | the whole release: checks, changelog, release notes, tests, commit, push, `main`, tag; then follows GitHub's installer build and offers to publish (see [Releasing on GitHub](apps/ampm_viewer/README.md#releasing-on-github)) |
| `viewer release-prep 2.2.0` | only the release files: version, changelog section, release notes |
| `viewer release-publish 2.2.0` | publish the draft GitHub release (needs `gh`) |
| **OHPAL DataHUB Setup** | |
| `datahub run` | launch it |
| `datahub test` | its tests |
| `datahub build` | compile it: `apps/datahub_setup/dist/datahub-setup-v<version>/` (no installer: copy the folder) |

Releases (the Windows setup and macOS disk image on GitHub's Releases page) are built
by GitHub Actions when a version tag is pushed: see
[Releasing on GitHub](apps/ampm_viewer/README.md#releasing-on-github).

The `run` and `test` tasks and `verify` use the environment as-is (they assume
you've run `setup`); the `build` tasks re-sync first so binaries are never frozen
against a stale environment. After changing a dependency or pulling a commit that
touches a `pyproject.toml` / `uv.lock`, re-run `just setup` before trusting them.

## Working without uv

The packages are standard PEP 621 projects, so they remain pip-installable for anyone who
just wants to use or build them. For development without uv, the workspace wiring
(`[tool.uv.sources]`) isn't read by pip, so install the members editable by hand instead:

```bash
pip install -e packages/ohpal_ampm -e apps/ampm_viewer
```

## Components

- [`packages/ohpal_ampm`](packages/ohpal_ampm/README.md): the AMPM analysis pipeline (`ohpal.ampm`)
- [`apps/ampm_viewer`](apps/ampm_viewer/README.md): the GUI application

## License

All rights reserved.

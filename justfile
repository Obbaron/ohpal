# ohpal/justfile: the workspace. Each app has its own recipes, in a module:
#   just viewer <recipe>     AMPM Viewer          (apps/ampm_viewer/justfile)
#   just datahub <recipe>    OHPAL DataHUB Setup  (apps/datahub_setup/justfile)
# `just` alone lists them all. Recipes can be chained: just clean viewer build

# PowerShell on Windows, sh on mac/linux (each module sets it too: settings
# don't carry over into modules)
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# AMPM Viewer: run, test, build, installer, release
mod viewer "apps/ampm_viewer"
# OHPAL DataHUB Setup: run, test, build (a one-off tool: no installer or release)
mod datahub "apps/datahub_setup"

# a build folder for the viewer's GUI scenarios (written against JR299)
test_build := env_var_or_default("AMPM_TEST_BUILD", "")

# list the recipes
[private]
default:
    @just --list --unsorted --list-submodules

# install every workspace package into the venv (editable)
setup:
    uv sync --all-packages

# check Python 3.11 64-bit, the imports and the ohpal namespace
verify:
    uv run --no-sync python -c "import sys,struct; assert sys.version_info[:2]==(3,11) and struct.calcsize('P')*8==64, 'Need Python 3.11 64-bit; found '+sys.version.split()[0]"
    uv run --no-sync python -c "import ohpal.ampm, ampm_viewer.shell.app, datahub_setup; import ohpal; assert type(ohpal.__path__).__name__=='_NamespacePath', 'ohpal collapsed to a regular package - check for a stray src/ohpal/__init__.py'; print('verify OK -', list(ohpal.__path__))"

# A module's recipes are run with `just` in the recipe, not as dependencies:
# a dependency like `datahub::test` needs just 1.43 or later.

# the tests that need no build folder: the libraries and DataHUB Setup
test:
    uv --directory packages/ohpal_core run --no-sync python -m pytest
    uv --directory packages/ohpal_samples run --no-sync python -m pytest
    uv --directory packages/ohpal_ampm run --no-sync python -m pytest
    just datahub test

# everything: `test`, then the viewer's GUI scenarios (a build folder, or AMPM_TEST_BUILD)
test-all build=test_build: test
    just viewer test {{ if build == "" { "" } else { quote(join(invocation_directory(), build)) } }}

# remove caches and both apps' build folders
clean:
    #!python
    import shutil, pathlib
    for app in ("apps/ampm_viewer", "apps/datahub_setup"):
        for sub in ("build", "dist"):
            shutil.rmtree(f"{app}/{sub}", ignore_errors=True)
    for d in [*pathlib.Path(".").rglob("__pycache__"), *pathlib.Path(".").rglob(".pytest_cache")]:
        shutil.rmtree(d, ignore_errors=True)

# a samples-template workbook for every build under a folder (default: data -> data/templates)
[group('tools')]
templates data="data" out="data/templates":
    uv run --no-sync python -m ohpal.ampm.batch {{data}} {{out}}

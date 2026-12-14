"""``ohpal.ampm`` loads its submodules when first used, not on import.

OHPAL DataHUB Setup uses ``ohpal.ampm.datahub`` alone (and ``setup_build``
for its file checks); its build leaves out numpy, polars, SciPy,
scikit-learn, trimesh and Shapely, so none of them may load on that path,
not even for the parts CSV check (standard library only since 2026-12-14).
Run in a fresh interpreter: the test session has loaded them all.
"""
import subprocess
import sys
import textwrap

HEAVY = ("numpy", "polars", "scipy", "sklearn", "trimesh", "shapely", "rtree", "networkx")


def _run(code: str) -> str:
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_datahub_path_loads_no_pipeline(tmp_path):
    """A whole scan, parts CSV checks and all (DataHUB Setup's test tree)."""
    from pathlib import Path

    tests = Path(__file__).resolve().parents[3] / "apps" / "datahub_setup" / "tests"
    loaded = _run(f"""
        import sys
        sys.path.insert(0, {str(tests)!r})
        import tree
        import ohpal.ampm.datahub as dh
        inp, out = tree.make(__import__("pathlib").Path({str(tmp_path)!r}))
        builds = dh.scan(inp, out)
        assert any(b.csv_check is not None for b in builds)
        heavy = {HEAVY!r}
        print(sorted(m for m in sys.modules if m.split(".")[0] in heavy))
        print(sorted(m for m in sys.modules if m.startswith("ohpal.")))
    """).splitlines()
    assert loaded[0] == "[]", f"loaded with ohpal.ampm.datahub: {loaded[0]}"
    assert loaded[1] == "['ohpal.ampm', 'ohpal.ampm.datahub', 'ohpal.ampm.setup_build']"


def test_names_still_there():
    """Everything the package offered is still reachable, loaded on first use."""
    out = _run("""
        import ohpal.ampm as a
        from ohpal.ampm import DataStore, create_or_load_config, load_config, masking
        print(DataStore.__module__, load_config.__module__, create_or_load_config.__module__,
              masking.__name__, a.stats.__name__, a.DataStore is DataStore)
        print(sorted(set(a.__all__) - set(dir(a))))
        try:
            a.no_such_thing
        except AttributeError as e:
            print("AttributeError", e)
    """).splitlines()
    assert out[0] == ("ohpal.ampm.datastore ohpal.ampm.config ohpal.ampm.config "
                      "ohpal.ampm.masking ohpal.ampm.stats True")
    assert out[1] == "[]"
    assert out[2].startswith("AttributeError") and "no_such_thing" in out[2]

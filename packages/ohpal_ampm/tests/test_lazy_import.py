"""``ohpal.ampm`` loads its submodules when first used, not on import.

OHPAL DataHUB Setup uses ``ohpal.ampm.datahub`` alone (and, for its parts
CSV check, ``parts``, ``setup_build`` and ``ohpal.core``); its build leaves
out SciPy, scikit-learn, trimesh and Shapely, so none of them may load on
that path. Run in a fresh interpreter: the test session has loaded them all.
"""
import subprocess
import sys
import textwrap

HEAVY = ("scipy", "sklearn", "trimesh", "shapely", "rtree", "networkx")


def _run(code: str) -> str:
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_datahub_path_loads_no_pipeline():
    loaded = _run(f"""
        import sys
        import ohpal.ampm.datahub
        from ohpal.ampm.parts import QuantAMParts
        from ohpal.ampm.setup_build import _is_quantam_csv
        from ohpal.core.build import BuildParts
        heavy = {HEAVY!r}
        print(sorted(m for m in sys.modules if m.split(".")[0] in heavy))
        print(sorted(m for m in sys.modules if m.startswith("ohpal.ampm.")))
    """).splitlines()
    assert loaded[0] == "[]", f"loaded with ohpal.ampm.datahub: {loaded[0]}"
    assert loaded[1] == "['ohpal.ampm.datahub', 'ohpal.ampm.parts', 'ohpal.ampm.setup_build']"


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

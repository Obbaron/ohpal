"""Application controller — the bridge between widgets and ohpal.

Owns the ``BuildSession`` and all threading. Widget signals call controller
methods; the controller talks to ohpal (heavy work off-thread) and writes the
session, which emits change signals the window reacts to. The controller never
touches widgets except to raise file dialogs / prompts (main-thread, modal).

Stage 2 adds the New / Open flows and the parquet-cache build:
- New  → prepare a fresh build (create config if missing) → DataStore setup.
- Open → open a prepared build; load-and-show if a cache exists, else prompt.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from PyQt6.QtCore import QObject, QThread
from PyQt6.QtWidgets import QFileDialog, QWidget

from . import colref, derive, stackbuild, uistate
from .message_dialog import ask as _ask, tell as _tell
from .datastore_settings import REQUIRED_COLUMNS
from .recents import RecentStore
from .state import BuildSession, QueryResult
from .workers import CacheWorker, QueryWorker, release_after

# Row budget for a plot query. A plot span can be the whole build (tens of
# millions of rows) but a scatter only draws ~150k points; the query is
# downsampled to this many rows to cap memory (derived group-stats like a
# per-part CoV are then computed on the sample — close, but approximate).
_PLOT_SAMPLE_ROWS = 1_000_000

# Correction (MeltVIEW melt-pool XY-bias): the raw input columns it needs loaded,
# and the source column an "override" writes back to. See ohpal.ampm.correction.
_CORR_SOURCE = "MeltVIEW melt pool (mean)"
_CORR_INPUTS = ("Demand X", "Demand Y", "LaserVIEW (mean)", _CORR_SOURCE)


class AppController(QObject):
    def __init__(self, window: QWidget, session: BuildSession) -> None:
        super().__init__(window)
        self._window = window
        self.session = session
        self._thread: QThread | None = None
        self._worker = None
        self._busy = False
        self._config: dict = {}
        self._setup_force = False  # True when the pending build should overwrite
        self._cache_cancelled = False  # Cancel pressed during a DataStore build
        self._columns: list[str] | None = None  # selected load columns (None = all)
        self._filter: list[str] = []  # active row-filter conditions (grid-live)
        self._base_df = None  # last raw grid query output, before shaping
        # Masking: drop points outside the STL layer polygons. The mask is built
        # off-thread (heavy, cached) on its own thread refs so it runs in parallel
        # with query/cache work, then applied as the first step of _shape.
        self._apply_mask = False       # Apply-mask toggle for this build
        self._mask_geom = None         # built Mask (dict[int, polygon]) or None
        self._mask_key = None          # (stl, layers, thickness) the mask is for
        self._mask_thread: QThread | None = None
        self._mask_worker = None
        # Correction recipe (on/machine/column/mode/output). Empty / on=False is
        # off. Applied inline in _shape (cheap numpy transform — no worker).
        self._correction: dict = {}
        # part_ids the active part assignment can put on the data (None = no
        # assignment) — lets an import report how many parts it matched.
        self._part_ids: set[str] | None = None
        # Parts the setup page's Part filter leaves out of the DataStore.
        self._excluded_parts: set[str] = set()
        self._build_root: Path | None = None
        self._opening: Path | None = None   # the build being loaded, while it loads
        # A one-off background job (Create Excel, DBSCAN part assignment) — kept
        # separate from the query thread so neither blocks the other.
        self._side_thread: QThread | None = None
        self._side_worker = None
        # DBSCAN part assignment: a long clustering job on its own thread.
        # ``_dbscan_wanted`` is "load" (reuse the saved labels while what they
        # depend on is unchanged, see DbscanWorker._params) or "force" (cluster
        # again), set when the method is chosen and acted on once the layers
        # are in the DataStore.
        self._dbscan_thread: QThread | None = None
        self._dbscan_worker = None
        self._dbscan_wanted: str | None = None
        # The Data tab's DBSCAN (a cluster column): one run at a time.
        self._cluster_thread: QThread | None = None
        self._cluster_worker = None
        # Per-group summaries (Parts view, per-part plots): each its own
        # thread over the built layers, any number at once.
        self._summary_jobs: set = set()
        # All queries (grid + per-plot spans) serialize through one worker to
        # avoid concurrent cache builds racing. Each item: dict(span, dest, label,
        # coalesce). Grid requests coalesce (latest wins); plot requests don't.
        self._queue: list[dict] = []
        self._current: dict | None = None
        self._recents = RecentStore()

    # -- entry points --------------------------------------------------
    def new_build(self) -> None:
        self._start("new")

    def open_build(self) -> None:
        self._start("open")

    def new_stack(self) -> None:
        """Make a stacked build (several step builds read as one) and open it
        like a new build: its setup page comes next."""
        if self._busy:
            return
        dlg = stackbuild.NewStackDialog(
            self._window, start_dir=self._recents.start_dir())
        if not dlg.exec() or dlg.chosen() is None:
            return
        folder, name, steps = dlg.chosen()
        if stackbuild.is_stack_folder(folder) and not _ask(
            self._window, "Replace the stacked build?",
            f"{folder.name} already holds a stacked build. Replace its steps "
            "with these? Its plots and settings are kept.",
            ok_text="Replace", cancel_text="Cancel",
        ):
            return
        self._recents.set_last_browse_dir(str(folder.parent))
        self._load(folder, "new", stack=(name, steps))

    def open_folder(self, path: Path) -> None:
        """Open a build named from outside the app: on the command line, as
        OHPAL DataHUB Setup's "Open in AMPM Viewer" does. Like Open, without
        its question: a build with a DataStore opens on its data, one without
        goes straight to the setup page (asking to open it was the request to
        set it up)."""
        if self._busy:
            return
        self._recents.set_last_browse_dir(str(Path(path).parent))
        self._load(Path(path), "open_direct")

    def is_open(self, path) -> bool:
        """Whether ``path`` is the build open here, or being opened."""
        def same(a) -> bool:
            if a is None:
                return False
            try:
                return os.path.samefile(a, path)
            except OSError:
                return os.path.normcase(os.path.abspath(a)) == os.path.normcase(
                    os.path.abspath(path))

        return same(self._build_root if self.session.store is not None else None) or (
            self._busy and same(self._opening))

    def is_busy(self) -> bool:
        """A build is loading, or a job that holds the build is running."""
        return self._busy

    def open_recent(self, path: str) -> None:
        """Open a build chosen from the Recent list (treated like Open)."""
        if self._busy:
            return
        self._load(Path(path), "open")

    def _start(self, mode: str) -> None:
        if self._busy:
            return
        title = "Prepare a new build" if mode == "new" else "Open a prepared build"
        chosen = QFileDialog.getExistingDirectory(
            self._window, title, self._recents.start_dir()
        )
        if not chosen:
            return
        # Remember where they were browsing (the picked folder's parent) so the
        # dialog can fall back to it next time even with no recents.
        self._recents.set_last_browse_dir(str(Path(chosen).parent))
        self._load(Path(chosen), mode)

    # -- side jobs (their own thread; never block or queue behind a query) --
    def _start_side(self, worker, on_done, on_error) -> None:
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(on_done)
        worker.error.connect(on_error)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_side)
        self._side_thread, self._side_worker = thread, worker
        thread.start()

    def _clear_side(self) -> None:
        self._side_thread = None
        self._side_worker = None

    # -- Parts table from a build folder (New ▸ Parts table) -------------
    _DBSCAN_KEYS = (("eps_xy", "EPS_XY", float), ("eps_z", "EPS_Z", float),
                    ("min_samples", "MIN_SAMPLES", int),
                    ("layers_per_chunk", "LAYERS_PER_CHUNK", int))

    def _set_dbscan_config(self, settings: dict) -> None:
        """Put DBSCAN settings (from the setup page, or saved with the build)
        over config.toml's, where the clustering and the K-distance plot read
        them."""
        if self._config is None:
            return
        for key, conf, kind in self._DBSCAN_KEYS:
            if settings.get(key) is not None:
                try:
                    self._config[conf] = kind(settings[key])
                except (TypeError, ValueError):
                    pass
        if "overlap_layers" in settings:  # None = Auto
            value = settings["overlap_layers"]
            self._config["OVERLAP_LAYERS"] = int(value) if value else None

    def dbscan_params(self) -> tuple[float, float, int]:
        """The build's DBSCAN settings (eps_xy, eps_z, min_samples), as the
        DataStore's DBSCAN part assignment would use them: the setup page's
        choice for this build, else config.toml's."""
        c = self._config or {}
        return (float(c.get("EPS_XY", 0.3)), float(c.get("EPS_Z", 0.06)),
                int(c.get("MIN_SAMPLES", 10)))

    def dbscan_chunking(self) -> tuple[int, int | None]:
        """config.toml's chunking for DBSCAN on the position: (layers per
        chunk, overlap layers or None for the least the Z radius needs)."""
        c = self._config or {}
        overlap = c.get("OVERLAP_LAYERS")
        return (int(c.get("LAYERS_PER_CHUNK", 11)),
                int(overlap) if overlap else None)

    def layer_thickness(self) -> float:
        """The build's layer thickness in mm (0.03 if unknown)."""
        return float(self.session.layer_thickness or 0.03)

    def create_excel(self) -> None:
        """Pick a build folder, then where to save that build's samples-
        template workbook (the build folder and its name to start with). Works
        on any build folder: it doesn't need (or create) a DataStore."""
        if self._side_thread is not None:
            self._window.set_status("Still working on the previous job…")
            return
        chosen = QFileDialog.getExistingDirectory(
            self._window, "Parts table: choose a build", self._recents.start_dir())
        if not chosen:
            return
        self._recents.set_last_browse_dir(str(Path(chosen).parent))
        build_root = Path(chosen)
        from .workers import TemplateWorker, find_build_inputs

        # Say so before asking where to save when there's nothing to use.
        if find_build_inputs(build_root) == (None, None):
            self._on_template_error(TemplateWorker.NOTHING)
            return
        name = re.sub(r"[^\w.\-() ]+", "_", build_root.name).strip() or "build"
        # The file dialog asks before replacing a file that is there.
        picked, _ = QFileDialog.getSaveFileName(
            self._window, "Save the Parts table", str(build_root / f"{name}_parts.xlsx"),
            "Excel workbook (*.xlsx)")
        if not picked:
            return
        out = Path(picked)
        if out.suffix.lower() != ".xlsx":
            out = out.with_name(out.name + ".xlsx")

        self._window.set_status(f"Writing the Parts table of {build_root.name}…")
        self._start_side(
            TemplateWorker(build_root, out),
            self._on_template_done, self._on_template_error)

    def _on_template_done(self, result) -> None:
        out, _kind, notes = result
        for note in notes:
            self._window.log_bus.log_line(note)
        self._window.set_status(f"Wrote the Parts table {out.name}"
                                + (f". {notes[0]}" if notes else "."))
        from .message_dialog import reveal

        reveal(out)   # (the folder, the file selected)

    def _on_template_error(self, message: str) -> None:
        self._window.set_status("The Parts table was not written.")
        _tell(self._window, "Couldn't write the Parts table", message)

    # -- load/prepare --------------------------------------------------
    def _load(self, build_root: Path, mode: str, stack=None) -> None:
        """Begin loading a build. The expensive part — loading/creating the config
        and constructing the DataStore, where the ~2s cold ``import ohpal`` (->
        polars) happens — runs on a worker thread so the window never freezes. The
        rest resumes on the main thread in ``_on_load_done``."""
        self._busy = True
        # A build with no config.toml needs one created. For Open, confirm first
        # (on the main thread, before the worker starts). A stacked build has
        # none of its own (its steps' are made as they're needed).
        create = (stack is None and not stackbuild.is_stack_folder(build_root)
                  and not (build_root / "config.toml").exists())
        if mode == "open" and create:
            if not self._confirm(
                "No DataStore found for this build.\n\n"
                "Would you like to create one?",
                ok_text="Create",
            ):
                self._finish_idle("Open cancelled: no DataStore.")
                return
            mode = "open_direct"   # asked: don't ask again once it's loaded
        self._opening = build_root
        self.session.begin_load(build_root.name)
        self._pump()  # paint "Loading <build>…" before the (threaded) heavy work
        self._start_load(build_root, mode, create, stack)

    def _start_load(self, build_root: Path, mode: str, create: bool,
                    stack=None) -> None:
        from .workers import LoadWorker

        thread = QThread(self)
        worker = LoadWorker(build_root, create=create, stack=stack)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(
            lambda res: self._on_load_done(build_root, mode, res))
        worker.error.connect(self._on_load_error)
        self._wire_teardown(thread, worker)
        self._thread, self._worker = thread, worker
        thread.start()

    def _on_load_error(self, message: str) -> None:
        self._opening = None
        self._finish_idle(None)
        self.session.fail(message)

    def _on_load_done(self, build_root: Path, mode: str, result) -> None:
        """Main-thread continuation once the worker has the config + store: set up
        session state, then decide whether to query the cache or go to setup."""
        config, store, source_dir, thickness, _elapsed = result
        self._opening = None
        self._config = config
        self._build_root = Path(build_root)
        self._columns = None  # all, unless this build saved a selection (below)
        self._filter = []     # a fresh build starts unfiltered
        # Overlay the part-assignment method the user chose at build time
        # (persisted per-build) — config.toml doesn't record it, so without this
        # a reopened cached build loses its part_id. Set before set_store so the
        # setup form it repopulates also shows the real choice.
        saved_state = uistate.load_state(store.cache_dir)
        saved_method = saved_state.get("part_method")
        if saved_method:
            self._config["METHOD"] = saved_method
        # DBSCAN settings chosen on the setup page (else config.toml's).
        self._set_dbscan_config(saved_state.get("dbscan") or {})
        # Direct's max distance and the Part filter, likewise.
        parts = saved_state.get("parts") or {}
        if parts.get("max_distance") is not None:
            self._config["MAX_DISTANCE_MM"] = parts["max_distance"] or None
        self._excluded_parts = set(parts.get("excluded") or [])
        self._config["EXCLUDED_PARTS"] = sorted(self._excluded_parts)
        # Restore the Apply-mask choice (also not in config.toml).
        self._apply_mask = bool(saved_state.get("apply_mask"))
        self._correction = dict(saved_state.get("correction") or {})
        # Load the same source columns the build was made with, not all of them.
        kept = [c for c in saved_state.get("load_columns") or []
                if c in store.columns]
        if kept:  # required columns always load, even if added since the build
            kept += [c for c in store.columns
                     if c in REQUIRED_COLUMNS and c not in kept]
        self._columns = kept or None
        cached, _total = self._cache_status(store)
        # Record this build in the recents list (before set_store so the backstage
        # refresh triggered by the load already sees it).
        self._recents.record(build_root, has_cache=cached > 0)
        name = store.name if stackbuild.is_stack(store) else build_root.name
        self.session.set_store(store, source_dir, name, thickness)
        # Apply the configured assignment so builds opened straight from cache
        # (no setup page) still surface part_id; a later build overrides it.
        self._apply_part_assignment(store, self._config.get("METHOD"))
        # Kick off the mask build now (parallel to the first query) if masking
        # was on for this build — the ready mask shapes the grid on arrival.
        self._ensure_mask()

        exists = cached > 0

        if mode in ("open", "open_direct"):
            if exists:
                self._begin_query(store)
            else:
                if mode == "open_direct" or self._confirm(
                    "No DataStore found for this build.\n\n"
                    "Would you like to create one?",
                    ok_text="Create",
                ):
                    self._setup_force = False
                    self._finish_idle(None)
                    self.session.require_setup(config, store.layers, store.columns, False)
                else:
                    self._finish_idle("Open cancelled: no DataStore.")
            return

        # mode == "new"
        if exists and stackbuild.is_stack(store):
            # A new stack over steps already in their DataStores: set it up
            # (one setup for every step); the layers built stay as they are.
            self._setup_force = False
            self._finish_idle(None)
            self.session.require_setup(config, store.layers, store.columns, True)
        elif exists:
            if self._confirm(
                "Existing DataStore found for this build.\n\n"
                "Would you like to overwrite it?",
                ok_text="Overwrite",
            ):
                self._setup_force = True
                self._finish_idle(None)
                self.session.require_setup(config, store.layers, store.columns, True)
            else:
                self._begin_query(store)  # keep the existing cache, just open it
        else:
            self._setup_force = False
            self._finish_idle(None)
            self.session.require_setup(config, store.layers, store.columns, False)

    # -- build the cache (from the setup page) -------------------------
    def build_datastore(
        self,
        scope: tuple[int, int] | None,
        thickness: float | None = None,
        recipe: dict | None = None,
    ) -> None:
        store = self.session.store
        if store is None or self._busy:
            return
        # Apply an edited layer thickness: reconstruct the store so the build
        # (and later queries, where Z = layer × thickness) use it.
        if (
            thickness
            and not stackbuild.is_stack(store)  # each step has its own
            and self.session.source_dir is not None
            and abs(thickness - self.session.layer_thickness) > 1e-9
        ):
            store = self._construct_store(self.session.source_dir, thickness)
            self.session.store = store
            self.session.layer_thickness = thickness
        # Part assignment (dhxml → part_id) per the chosen recipe, else config.
        method = (recipe or {}).get("part_method") or self._config.get("METHOD")
        dbscan = (recipe or {}).get("dbscan")
        if dbscan:  # the setup page's DBSCAN settings, kept with this build
            self._set_dbscan_config(dbscan)
            uistate.set_dbscan(store.cache_dir, dbscan)
        # Direct's max distance (0 / None: no limit) and the Part filter.
        parts = dict(uistate.load_state(store.cache_dir).get("parts") or {})
        if (method or "").lower() == "direct" and recipe is not None:
            self._config["MAX_DISTANCE_MM"] = recipe.get("max_distance")
            parts["max_distance"] = recipe.get("max_distance") or 0
        self._excluded_parts = set((recipe or {}).get("excluded_parts") or [])
        self._config["EXCLUDED_PARTS"] = sorted(self._excluded_parts)
        parts["excluded"] = sorted(self._excluded_parts)
        uistate.set_parts(store.cache_dir, parts)
        # DBSCAN: a rebuild reuses the saved labels unless their inputs
        # changed (layers, source files, parts CSV, STL, settings); the worker
        # checks. Columns, correction or renames don't touch them.
        self._apply_part_assignment(store, method)
        # Persist the choice (config.toml doesn't record it) and keep the
        # in-memory config in step, so reopening this cached build re-applies it.
        self._config["METHOD"] = method
        uistate.set_part_method(store.cache_dir, method)
        # Masking toggle (persist like part_method) — build the mask off-thread
        # so it's ready to shape the grid once the cache query returns.
        self._apply_mask = bool((recipe or {}).get("apply_mask"))
        uistate.set_apply_mask(store.cache_dir, self._apply_mask)
        self._ensure_mask()
        # Correction recipe (persist like masking) — applied inline in _shape.
        corr = dict((recipe or {}).get("correction") or {})
        corr["on"] = bool((recipe or {}).get("apply_correction"))
        self._correction = corr
        uistate.set_correction(store.cache_dir, corr)
        # Column renames chosen on the setup form — authoritative for this build.
        # Applied as display names in _shape (after mask/correct, which use raw
        # names); persisted via the normal _save_ui path.
        self.session.renames = dict((recipe or {}).get("renames") or {})
        uistate.set_renames(store.cache_dir, self.session.renames)
        # Restrict later queries to the columns the user kept (None = all).
        self._columns = (recipe or {}).get("columns") or None
        uistate.set_load_columns(store.cache_dir, self._columns)
        if scope is None:
            layers = list(store.layers)
        else:
            lo, hi = scope
            layers = [L for L in store.layers if lo <= L <= hi]
        if not layers:
            self.session.fail("No layers in the selected range.")
            return
        self._busy = True
        self.session.begin_load("DataStore")
        self._start_cache(store, layers, self._setup_force)

    # -- config helpers ------------------------------------------------
    @staticmethod
    def _construct_store(source_dir: Path, layer_thickness: float):
        from ohpal.ampm import DataStore

        return DataStore(source_dir, layer_thickness=layer_thickness)

    def _apply_part_assignment(self, store, method: str) -> None:
        """Configure the store's part assignment for the chosen method.

        ``dhxml`` → bounding-box containment from the build's .dhxml.
        ``direct`` → nearest part centre from the QuantAM parts CSV (capped by
        the config's MAX_DISTANCE_MM). ``dbscan`` → per-point labels from a
        clustering run that needs the layers built first, so it is only *asked
        for* here (``_dbscan_wanted``) and started by
        ``_start_dbscan_if_wanted``; until it finishes there is no part_id. Any
        other method clears assignment. A load failure is surfaced but
        non-fatal — the build proceeds without part_id.
        """
        m = (method or "").lower()
        self._dbscan_wanted = None
        if stackbuild.is_stack(store):
            self._apply_stack_parts(store, m)
            return
        if m == "dbscan" and (self._config or {}).get("PARTS_CSV"):
            store.set_part_assignment(None)
            self._part_ids = None
            self._dbscan_wanted = "load"
            return
        if m == "dhxml":
            dhxml = (self._config or {}).get("DHXML")
            if dhxml:
                try:
                    from ohpal.ampm.parts import BuildStartedDHXML

                    table = BuildStartedDHXML.from_dhxml(dhxml).parts_table()
                    store.set_part_assignment(table, method="bbox")
                    self._note_part_ids(table)
                    return
                except Exception as exc:  # noqa: BLE001
                    self.session.fail(f"Could not load DHXML parts: {exc}")
        elif m == "direct":
            parts_csv = (self._config or {}).get("PARTS_CSV")
            if parts_csv:
                try:
                    from ohpal.ampm.parts import QuantAMParts

                    table = QuantAMParts.from_path(parts_csv).parent_parts()
                    store.set_part_assignment(
                        table, method="nearest",
                        max_distance_mm=(self._config or {}).get("MAX_DISTANCE_MM"),
                    )
                    self._note_part_ids(table)
                    return
                except Exception as exc:  # noqa: BLE001
                    self.session.fail(f"Could not load parts CSV: {exc}")
        store.set_part_assignment(None)
        self._part_ids = None

    def _apply_stack_parts(self, store, method: str) -> None:
        """A stacked build's part assignment: each step's own parts (its own
        parts CSV / .dhxml), named ``S<step> <part>``. DBSCAN isn't offered
        for a stack."""
        ids: set[str] = set()
        failed = []
        for step in store.steps:
            try:
                found = stackbuild.step_part_table(step.config, method)
            except Exception as exc:  # noqa: BLE001 - that step goes without
                failed.append(f"{step.label}: {exc}")
                found = None
            if found is None:
                store.set_step_part_assignment(step.index, None)
                continue
            table, options = found
            if method == "direct":  # the stack's one setting, if one was chosen
                options["max_distance_mm"] = (self._config or {}).get(
                    "MAX_DISTANCE_MM", options.get("max_distance_mm"))
            store.set_step_part_assignment(step.index, table, **options)
            ids |= {derive.norm_key(f"{step.label} {v}")
                    for v in table["part_id"].to_list() if v is not None}
        if failed:
            self.session.fail("Could not load the parts of "
                              + "; ".join(failed))
        self._part_ids = ids or None

    def part_names(self, method: str) -> list[str]:
        """The parts ``method`` assigns, as the data will name them (a stacked
        build's with their step). DBSCAN matches its clusters to the parts
        CSV's parts."""
        return [name for name, _x, _y in self.part_positions(method)]

    def part_positions(self, method: str) -> list[tuple[str, float | None, float | None]]:
        """``(part id, x centre, y centre)`` of each part ``method`` assigns,
        in mm, for the setup page's Part filter (None where the table has no
        centre)."""
        m = (method or "").lower()
        store = self.session.store
        tables: list[tuple[str, object]] = []  # (id prefix, parts table)
        if store is not None and stackbuild.is_stack(store):
            for step in store.steps:
                found = stackbuild.step_part_table(
                    step.config, "direct" if m == "dbscan" else m)
                if found is not None:
                    tables.append((f"{step.label} ", found[0]))
        else:
            cfg = self._config or {}
            if m == "dhxml" and cfg.get("DHXML"):
                from ohpal.ampm.parts import BuildStartedDHXML

                tables.append(("", BuildStartedDHXML.from_dhxml(
                    cfg["DHXML"]).parts_table()))
            elif m in ("direct", "dbscan") and cfg.get("PARTS_CSV"):
                from ohpal.ampm.parts import QuantAMParts

                tables.append(("", QuantAMParts.from_path(
                    cfg["PARTS_CSV"]).parent_parts()))
        out: dict[str, tuple] = {}  # in order, once each
        for prefix, table in tables:
            xs = (table["x_center"].to_list() if "x_center" in table.columns
                  else [None] * table.height)
            ys = (table["y_center"].to_list() if "y_center" in table.columns
                  else [None] * table.height)
            for pid, x, y in zip(table["part_id"].to_list(), xs, ys):
                if pid is not None:
                    out.setdefault(f"{prefix}{pid}", (x, y))
        return [(name, x, y) for name, (x, y) in out.items()]

    # -- build inputs ------------------------------------------------------
    _INPUT_FILES = {
        "DHXML": ("Choose the build's .dhxml", "Build layout (*.dhxml)"),
        "STL": ("Choose the build's STL", "STL files (*.stl)"),
        "PARTS_CSV": ("Choose the QuantAM parts CSV", "Parts CSV (*.csv)"),
    }

    def browse_input(self, key: str) -> dict | None:
        """Let the user choose one of the build's inputs (``key``: SOURCE,
        DHXML, STL or PARTS_CSV) and keep it in the build's config.toml.
        Returns the updated config for the setup page; None if nothing was
        chosen, or for a new packet source, which reloads the build (its
        layers and columns come from the packets)."""
        root, store = self._build_root, self.session.store
        if root is None or store is None or self._busy:
            return None
        if stackbuild.is_stack(store):
            return None  # each step's inputs are its own build's
        current = (self._config or {}).get(key)
        if key == "SOURCE":
            chosen = QFileDialog.getExistingDirectory(
                self._window, "Choose the packet source folder",
                str(current or root))
        else:
            title, kind = self._INPUT_FILES[key]
            start = Path(current).parent if current else root
            chosen, _ = QFileDialog.getOpenFileName(
                self._window, title, str(start), f"{kind};;All files (*)")
        if not chosen:
            return None
        path = Path(chosen)
        try:
            write_config_path(root, key, path)
        except OSError as exc:
            self.session.fail(f"Could not update config.toml: {exc}")
            return None
        if key == "SOURCE":
            self._load(root, "new")
            return None
        self._config[key] = path
        if key == "STL":
            self._mask_geom = None  # sliced again from the new STL
            self._mask_key = None
        return self._config

    # -- info ----------------------------------------------------------------
    def build_info(self) -> tuple[str, list, str]:
        """The loaded build's properties for the Info page: ``(name,
        [(heading, [(label, value), ...]), ...], folder)``."""
        import os
        from datetime import datetime

        store = self.session.store
        if store is None:
            return "", [], ""
        cfg = self._config or {}
        stack = stackbuild.is_stack(store)
        root = self._build_root
        layers = list(store.layers)
        built = store.cached_layers()

        about = [("Type", "Stacked build" if stack else "Single build"),
                 ("Location", str(root) if root else "")]
        if stack:
            about.append(("Steps", stackbuild.step_summary(store)))

        dirs = [Path(store.cache_dir)]
        if stack:
            dirs += [Path(s.store.cache_dir) for s in store.steps]
        size, newest = 0, 0.0
        for d in dirs:
            try:
                for e in os.scandir(d):
                    if e.is_file():
                        st = e.stat()
                        size += st.st_size
                        if e.name.endswith(".parquet"):
                            newest = max(newest, st.st_mtime)
            except OSError:
                continue
        n = len(layers)
        span = f"{min(layers)} - {max(layers)} ({n:,} layers)" if layers else "none"
        thick = ("each step's own" if stack
                 else f"{self.session.layer_thickness:g} mm")
        loaded = len(self._columns) if self._columns else len(store.columns)
        datastore = [
            ("Layers", span),
            ("Built", f"{len(built):,} of {n:,} layers"),
            ("Size on disk", _size_text(size)),
            ("Last built", datetime.fromtimestamp(newest).strftime(
                "%Y-%m-%d %H:%M") if newest else "never"),
            ("Layer thickness", thick),
            ("Columns", f"{loaded} of {len(store.columns)} loaded"),
        ]
        layout = getattr(store, "layout", None)
        if layout is not None:
            datastore.append(("Packet data", (
                "DataHUB export, current layout" if layout.kind == "current"
                else "DataHUB export, older layout (no focus, laser power, "
                     "back reflection or median columns)")))

        method = str(cfg.get("METHOD") or "none").lower()
        parts = {"direct": "Direct", "dhxml": "DHXML", "dbscan": "DBSCAN"}.get(
            method, "Off")
        if method == "direct":
            md = cfg.get("MAX_DISTANCE_MM")
            parts += f" (max distance {md:g} mm)" if md else " (no distance limit)"
        if self._excluded_parts and parts != "Off":
            parts += f"; {len(self._excluded_parts)} parts filtered out"
        corr = self._correction or {}
        processing = [
            ("Masking", "On" if self._apply_mask else "Off"),
            ("Part assignment", parts),
            ("Correction", ("On, " + ("overriding the column"
                                      if corr.get("mode") == "override"
                                      else f"as '{corr.get('output')}'"))
             if corr.get("on") else "Off"),
        ]

        notes = cfg.get("STACK_INPUTS") or {}
        inputs = [("Packet source" if not stack else "Steps' packets",
                   str(cfg.get("SOURCE") or "") if not stack
                   else f"{len(store.steps)} steps")]
        for key, label in (("STL", "STL"), ("PARTS_CSV", "Parts CSV"),
                           ("DHXML", "DHXML")):
            value = notes.get(key) if stack else cfg.get(key)
            inputs.append((label, str(value) if value else "not found"))

        sections = [("About", about), ("DataStore", datastore),
                    ("Processing", processing), ("Inputs", inputs)]
        return self.session.build_name, sections, str(root) if root else ""

    def _note_part_ids(self, table) -> None:
        try:
            self._part_ids = {
                derive.norm_key(v) for v in table["part_id"].to_list()
                if v is not None}
        except Exception:  # noqa: BLE001 — coverage reporting is best-effort
            self._part_ids = None

    def assigned_part_ids(self) -> set[str] | None:
        """Every part id the active assignment can put on the data (normalised
        like join keys), or None when unknown / no assignment."""
        return set(self._part_ids) if self._part_ids is not None else None

    def source_column_names(self) -> list[str]:
        """ORIGINAL names of the source columns in the loaded frame, plus the
        corrected column ``_shape`` injects — the base a macro pre-check
        simulates renames / removals on."""
        base = list(self._base_df.columns) if self._base_df is not None else []
        c = self._correction
        if c.get("on") and c.get("mode") != "override":
            out = (c.get("output") or "").strip() or f"{_CORR_SOURCE} corrected"
            if out not in base:
                base.append(out)
        return base

    @staticmethod
    def _cache_status(store) -> tuple[int, int]:
        """(cached_layers, total_layers). One directory read (per step, for a
        stacked build) instead of a ``.exists()`` stat per layer."""
        return len(store.cached_layers()), len(store.layers)

    @staticmethod
    def _pump() -> None:
        """Flush pending UI events so a just-set status / spinner actually paints
        before a blocking stretch of work on the main thread."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.processEvents()

    def current_config(self) -> dict:
        return self._config

    def cache_exists(self, store=None) -> bool:
        store = store or self.session.store
        if store is None:
            return False
        return self._cache_status(store)[0] > 0

    # -- prompts / state -----------------------------------------------
    def _confirm(self, text: str, *, ok_text: str = "Yes") -> bool:
        return _ask(self._window, "DataStore", text,
                    ok_text=ok_text, cancel_text="Cancel")

    def _finish_idle(self, status: str | None) -> None:
        self._busy = False
        if status is not None:
            self.session.fail(status)

    # -- grid navigation (single layer) --------------------------------
    def show_layer(self, layer: int) -> None:
        """Show one layer in the grid (snapped; grid-only, coalesced)."""
        store = self.session.store
        if store is None:
            return
        pool = self.available_layers() or list(store.layers)
        L = min(pool, key=lambda x: abs(x - layer))
        if L == self.session.current_layer and self.session.result is not None:
            return
        self._request((L, L), self._deliver_grid, f"layer {L}", coalesce=True)

    def _resolve_span(self, mode: str, lo=None, hi=None) -> tuple[int, int]:
        layers = self.session.store.layers

        def snap(v):
            return min(layers, key=lambda x: abs(x - v))

        if mode == "all":
            return layers[0], layers[-1]
        lo = snap(lo if lo is not None else layers[0])
        hi = snap(hi if hi is not None else layers[-1])
        return (lo, hi) if lo <= hi else (hi, lo)

    # -- per-plot span query (its own dataset, not the grid's) ---------
    def query_for(self, mode: str, lo, hi, on_raw, columns=None,
                  sample: bool = True) -> None:
        """Query a plot's span off-thread; call ``on_raw(raw_df)`` when ready.

        Shaping (derived/removed columns) is applied by the caller via ``shape``
        so a plot can re-shape without re-querying. A plot's span can be the
        whole build (tens of millions of rows) but it only draws ~150k points,
        so the query is downsampled to a bounded budget to cap memory, and
        ``columns`` (source names) limits it to what the plot depends on
        (None: every loaded column). ``sample=False`` brings every row (an
        export: its numbers must come from all of the data).
        """
        store = self.session.store
        if store is None:
            return
        qlo, qhi = self._resolve_span(mode, lo, hi)
        label = f"plot layer {qlo}" if qlo == qhi else f"plot layers {qlo}–{qhi}"
        # quiet: no global loading UI — the plot tab shows its own overlay.
        self._request(
            (qlo, qhi), lambda res: on_raw(res.df), label, coalesce=False,
            quiet=True, sample_to=_PLOT_SAMPLE_ROWS if sample else None,
            columns=columns,
        )

    def export_sources(self, spec: dict, state: dict | None = None) -> list[str] | None:
        """The source columns an Excel export's query needs (None: every
        loaded column): the columns it writes, what its filters read (when it
        respects them), what calculated ones among those are made from, and
        the load recipe's inputs. ``state``: a shaping snapshot (a macro's
        export) to read the calculations, renames and filters from."""
        from . import export, plotneeds

        store = self.session.store
        cols = export.columns_for(spec)
        if store is None or cols is None:
            return None
        s = self.session
        derivations = state["derivations"] if state else s.derivations
        renames = state["renames"] if state else s.renames
        filters = ((state["filters"] if state else self.filters())
                   if spec.get("respect_filters") else [])
        loaded = self._query_columns(store)
        need = plotneeds.depends_on(cols, derivations=derivations, filters=filters)
        if renames.get("part_id", "part_id") in need:
            need.add("part_id")
        return plotneeds.sources_for(
            need, derivations=derivations, renames=renames,
            available=loaded if loaded is not None else store.columns,
            extra=self.pipeline_columns())

    def pipeline_columns(self) -> list[str]:
        """Source columns the load recipe reads while shaping (masking,
        correction), when those are on: a plot's narrowed query brings them
        too, so its rows are shaped like the grid's."""
        cols: list[str] = []
        if self._apply_mask:
            cols += list(self._MASK_COLS)
        if self._correction.get("on"):
            cols += list(_CORR_INPUTS)
        return cols

    def plot_sources(self, spec, row_filter) -> list[str] | None:
        """The source columns a session-linked plot's query needs (None:
        every column)."""
        from . import plotneeds

        store = self.session.store
        if store is None:
            return None
        loaded = self._query_columns(store)
        return plotneeds.source_columns(
            spec, derivations=self.session.derivations,
            renames=self.session.renames, filters=row_filter,
            available=loaded if loaded is not None else store.columns,
            extra=self.pipeline_columns())

    def known_columns(self) -> list[str]:
        """The display columns the full data has (for checking a narrowed
        plot frame lacks none it should have)."""
        return self._derivable_columns()

    # -- query queue (serialized worker) -------------------------------
    def _request(self, span, dest, label: str, coalesce: bool,
                 quiet: bool = False, sample_to: int | None = None,
                 columns=None) -> None:
        if coalesce:  # drop any still-queued grid request; keep the latest
            self._queue = [r for r in self._queue if not r["coalesce"]]
        self._queue.append({
            "span": span, "dest": dest, "label": label,
            "coalesce": coalesce, "quiet": quiet, "sample_to": sample_to,
            "columns": columns,
        })
        if not self._busy:
            self._start_next()

    def _start_next(self) -> None:
        if self._busy or not self._queue:
            return
        req = self._queue.pop(0)
        self._current = req
        self._busy = True
        if not req["quiet"]:
            self.session.begin_load(req["label"], log=False)
        self._start_query(self.session.store, req["span"], req.get("sample_to"),
                          req.get("columns"))

    def _begin_query(self, store) -> None:
        first = self._landing_layer(store)
        self._busy = False  # release the load guard; the query queue takes over
        self._start_dbscan_if_wanted(store)
        self._request((first, first), self._deliver_grid, f"layer {first}",
                      coalesce=True)

    def _query_columns(self, store) -> list[str] | None:
        """Columns to request: the user's kept set, plus part_id when the
        store has an active assignment (it's virtual, not in the kept set)."""
        if self._columns is None:
            return None
        cols = list(self._columns)
        if "part_id" in store.columns and "part_id" not in cols:
            cols.append("part_id")
        return cols

    def _start_query(self, store, layers: tuple[int, int],
                     sample_to: int | None = None, columns=None) -> None:
        thread = QThread(self)
        worker = QueryWorker(
            store, layers, columns=columns or self._query_columns(store),
            row_cap=None, sample_to=sample_to,
        )  # virtualised grid: no cap; plots pass a sample budget + columns
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_query_finished)
        worker.error.connect(self._on_worker_error)
        self._wire_teardown(thread, worker)
        self._thread, self._worker = thread, worker
        thread.start()

    def _start_cache(self, store, layers: list[int], force: bool) -> None:
        # Summary jobs read layer files the build is about to write: stop them
        # (a plot offers Read again; the Parts view reads once it's done).
        for job in list(self._summary_jobs):
            job.cancel()
        for job in list(self._summary_jobs):  # (each stops after its layer)
            try:
                job.thread.wait(10_000)
            except RuntimeError:  # already gone
                pass
        thread = QThread(self)
        worker = CacheWorker(store, layers, force=force)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.session.cache_progress)
        worker.finished.connect(
            lambda n, s=store, total=len(layers): self._on_cache_ended(s, n, total))
        worker.error.connect(self._on_worker_error)
        worker.error.connect(lambda _m: self._window.set_build_cancel(None))
        self._wire_teardown(thread, worker)
        self._thread, self._worker = thread, worker
        self._cache_cancelled = False
        self._window.set_build_cancel(self.cancel_build)
        thread.start()

    def building(self) -> bool:
        """A DataStore build is running (its layer files are being written)."""
        return self._thread is not None and isinstance(self._worker, CacheWorker)

    def cancel_build(self) -> None:
        """Stop a DataStore build after the layer it is on. The layers already
        built are kept (a later build carries on from them)."""
        worker = self._worker
        if isinstance(worker, CacheWorker):
            self._cache_cancelled = True
            try:
                worker.cancel()
            except RuntimeError:  # already gone: it finished meanwhile
                pass
            self._window.set_status("Stopping the build after this layer…")

    def _on_cache_ended(self, store, built: int, total: int) -> None:
        self._window.set_build_cancel(None)
        if self._cache_cancelled and built < total:
            self._cache_cancelled = False
            self._busy = False
            self._dbscan_wanted = None  # nothing to cluster: the build stopped
            self._window.build_cancelled(built, total, not self._setup_force)
            return
        self._cache_cancelled = False
        self._on_cache_finished(store)

    def _wire_teardown(self, thread: QThread, worker) -> None:
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        # Only clear if this is still the current thread — a query chained off a
        # cache build starts a new thread before the old one finishes tearing
        # down, and we must not null the new references.
        thread.finished.connect(lambda t=thread: self._clear_thread(t))

    def _on_query_finished(self, result) -> None:
        self._busy = False
        req = self._current
        self._current = None
        if req is not None:
            req["dest"](result)  # grid → _deliver_grid; plot → its callback
        self._start_next()  # run the next queued request, if any

    def _deliver_grid(self, result) -> None:
        # The mask can arrive while this query was in flight and rule its layer
        # out (nothing of the part there). Don't show an empty layer the selector
        # can't even reach — go to the lowest layer that has data instead.
        avail = self.available_layers()
        if avail and result.layers[0] not in avail:
            target = self._landing_layer()
            self._request((target, target), self._deliver_grid,
                          f"layer {target}", coalesce=True)
            return
        self.session.current_layer = result.layers[0]
        self._base_df = result.df  # keep the raw output for re-shaping
        self._publish_grid(result.layers)

    def _publish_grid(self, layers) -> None:
        """Shape + filter the current base frame and push it to the grid."""
        if self._base_df is None:
            return
        shaped = self._shape(self._base_df)
        display = derive.filter_rows(shaped, self._filter)
        self.session.set_result(
            QueryResult(display, shaped.height, display.height, layers)
        )

    def refresh_grid(self) -> None:
        """Re-shape + re-filter the current grid in place (no re-query)."""
        if self._base_df is None:
            return
        L = self.session.current_layer
        self._publish_grid((L, L))

    # -- row filter (grid-live; plots snapshot it at creation) ---------
    def filters(self) -> list[str]:
        return list(self._filter)

    def set_filters(self, conditions, *, refresh: bool = False) -> None:
        """Replace the whole filter list (used to restore persisted filters)."""
        self._filter = [c for c in (conditions or []) if (c or "").strip()]
        if refresh:
            self.refresh_grid()

    def add_filter(self, condition: str) -> None:
        text = (condition or "").strip()
        if text:
            self._filter.append(text)
            self.refresh_grid()

    def edit_filter(self, index: int, condition: str) -> None:
        text = (condition or "").strip()
        if 0 <= index < len(self._filter) and text:
            self._filter[index] = text
            self.refresh_grid()

    def remove_filter(self, index: int) -> None:
        if 0 <= index < len(self._filter):
            self._filter.pop(index)
            self.refresh_grid()

    def remove_last_filter(self) -> None:
        if self._filter:
            self._filter.pop()
            self.refresh_grid()

    def reset_filters(self) -> None:
        if self._filter:
            self._filter = []
            self.refresh_grid()

    # -- column shaping (derive, then drop removed) --------------------
    def shape(self, df):
        """Apply the derived + removed-column pipeline to any frame. Public so a
        plot can re-shape its own span without re-querying."""
        return self._shape(df)

    def shape_filtered(self, df, conditions):
        """Shape, then apply a plot's snapshotted row filter (after derivation)."""
        return derive.filter_rows(self._shape(df), conditions or [])

    def current_columns(self) -> list[str]:
        """Column names currently shown in the grid (after rename + derive, less
        removed) — the set a rename validates against."""
        if self._base_df is None:
            return [d["name"] for d in self.session.derivations]
        cols = [self.session.renames.get(c, c) for c in self._base_df.columns]
        extra = self._correction_new_column()
        if extra and extra not in cols:
            cols.append(extra)  # the corrected column _shape injects
        cols += [d["name"] for d in self.session.derivations]
        return [c for c in cols if c not in self.session.removed]

    def _derivable_columns(self) -> list[str]:
        """Names a new derivation / filter may reference and collide with:
        renamed source columns plus derived names. Unlike ``current_columns``
        this keeps *removed* columns, because the removed drop happens after
        derivations run, so a derivation may still reference them."""
        base = []
        if self._base_df is not None:
            base = [self.session.renames.get(c, c) for c in self._base_df.columns]
        extra = self._correction_new_column()
        if extra and extra not in base:
            base.append(extra)  # the corrected column _shape injects
        return base + [d["name"] for d in self.session.derivations]

    def _original_source_name(self, display: str) -> str:
        """The original datastore name whose current display is ``display``
        (or ``display`` itself if it was never renamed)."""
        for orig, cur in self.session.renames.items():
            if cur == display:
                return orig
        return display

    # -- part assignment ------------------------------------------------
    def part_id_display(self) -> str:
        """The current (possibly renamed) display name of the ``part_id``
        column — the name actions should reference."""
        return self.session.renames.get("part_id", "part_id")

    def has_part_assignment(self) -> bool:
        """True when the loaded build has a usable ``part_id`` — i.e. a
        successful part assignment, so the data carries real part values (not
        all null / ``"noise"``). The contextual Parts toolbar group keys off
        this. Checks the raw base frame, which still holds the original name."""
        import polars as pl

        df = self._base_df
        if df is None or "part_id" not in df.columns:
            return False
        try:
            real = df.select(
                pl.col("part_id").is_not_null() & (pl.col("part_id") != "noise")
            ).to_series()
            return bool(real.any())
        except Exception:  # noqa: BLE001 — never let a probe break the toolbar
            return False

    def has_parts_csv(self) -> bool:
        """True when this build has a QuantAM parts CSV (for Import from parts
        CSV). The dhxml carries only geometry."""
        return bool((self._config or {}).get("PARTS_CSV"))

    def _parts_csvs(self) -> list[tuple[str, str, dict]]:
        """``(part_id prefix, parts CSV, its build's config)`` for this build:
        its one CSV, or each step's own for a stacked build (whose part ids
        carry the step). Raises when there's none."""
        store = self.session.store
        if store is not None and stackbuild.is_stack(store):
            out = [(f"{s.label} ", s.config.get("PARTS_CSV"), s.config)
                   for s in store.steps]
            missing = [p.strip() for p, path, _c in out if not path]
            if missing:
                raise ValueError(
                    f"Step {', '.join(missing)} of this stacked build has no "
                    "parts CSV.")
            return out
        path = (self._config or {}).get("PARTS_CSV")
        if not path:
            raise ValueError("This build has no parts CSV configured.")
        return [("", path, self._config or {})]

    def _assigned_parts(self, config: dict):
        """The parts table the active part assignment names the data's parts
        from, when that isn't the parts CSV itself: the .dhxml's (DHXML
        assignment). None for Direct and DBSCAN, whose ids are the CSV's."""
        method = str((self._config or {}).get("METHOD") or "").lower()
        if method == "dhxml" and config.get("DHXML"):
            from ohpal.ampm.parts import BuildStartedDHXML

            return BuildStartedDHXML.from_dhxml(config["DHXML"]).parts_table()
        return None

    def _build_parts(self):
        """The parts the active assignment names, with their positions:
        the .dhxml's (DHXML) or the parts CSV's (Direct, DBSCAN); None without
        an assignment, or for a stacked build."""
        store = self.session.store
        if store is not None and stackbuild.is_stack(store):
            return None
        cfg = self._config or {}
        method = str(cfg.get("METHOD") or "").lower()
        if method == "dhxml" and cfg.get("DHXML"):
            from ohpal.ampm.parts import BuildStartedDHXML

            return BuildStartedDHXML.from_dhxml(cfg["DHXML"]).parts_table()
        if method in ("direct", "dbscan") and cfg.get("PARTS_CSV"):
            from ohpal.ampm.parts import QuantAMParts

            return QuantAMParts.from_path(cfg["PARTS_CSV"]).parent_parts()
        return None

    def excel_key_alignment(self, path, sheet: str, key_h: str) -> dict | None:
        """For an Excel sheet that gives each row's XY box (the samples
        template): {its key: the build's key for the part at that place}, both
        normalised like join keys. The template names parts as the .dhxml does
        (``1`` ... ``15``); with Direct assignment the data names them as the
        parts CSV does (``Part(2)`` ... ``Part(16)`` when QuantAM's ``Part(1)``
        was deleted), and by name each part would get its neighbour's values.
        None when the sheet has no boxes or the build no assignment."""
        import re

        from ohpal.ampm.parts import match_parts_by_position

        from .excel_dialog import read_part_boxes

        if re.sub(r"[\s_\-]+", "", str(key_h).lower()) not in ("partid", "part"):
            return None  # keyed on something else: as written
        boxes = read_part_boxes(path, sheet, key_h)
        parts = self._build_parts() if boxes is not None else None
        if parts is None:
            return None
        found, _lost, _contested = match_parts_by_position(
            parts.select("part_id", "x_center", "y_center"), boxes)
        if not found:
            return None
        return {key: derive.norm_key(pid) for pid, key in found.items()}

    def parts_csv_match(self) -> dict:
        """How the last read of the parts CSV matched its parts to the build's
        by position: ``{"matched": n, "unmatched": [ids], "contested": [ids]}``
        (all empty when it didn't need to: Direct / DBSCAN)."""
        return dict(getattr(self, "_csv_match", None)
                    or {"matched": 0, "unmatched": [], "contested": []})

    def parts_csv_sections(self, *, variant: str = "1"):
        """Every section of the QuantAM parts CSV as ``(name, body_df)`` pairs,
        for the Import-parts-CSV picker. (A stacked build: each step's, with
        its part ids taking the step, ``S2 Part(3)``, joined per section.)

        Each ``body_df`` is keyed by ``part_id`` with the section's own data
        columns; support rows (the ``.s`` variant of "Sr. No.") are dropped,
        leaving one row per placed part. The Parent Parts section is left out:
        it is the CSV's own index of parts (part assignment reads it), not
        data to import.

        ``part_id`` is the id part assignment puts on the grid, NOT the bare
        "Source Index": a name placed several times (a parametric build) is one
        row per copy, each ``Name#<instance>`` and carrying that copy's own
        values. Rows are matched to their instance by "Sr. No."
        (``"<instance>.<variant>"``); a row with no usable instance number falls
        back to its bare name."""
        import polars as pl

        merged: dict[str, list] = {}
        report = {"matched": 0, "unmatched": [], "contested": []}
        for prefix, path, config in self._parts_csvs():
            target = self._assigned_parts(config)
            sections, rep = self._csv_sections(path, variant, target)
            report["matched"] += rep["matched"]
            report["unmatched"] += [f"{prefix}{p}" for p in rep["unmatched"]]
            report["contested"] += [f"{prefix}{p}" for p in rep["contested"]]
            for name, body in sections:
                merged.setdefault(name, []).append(
                    stackbuild.prefix_part_ids(body, prefix))
        self._csv_match = report
        return [(name, bodies[0] if len(bodies) == 1
                 else pl.concat(bodies, how="diagonal_relaxed"))
                for name, bodies in merged.items()]

    @staticmethod
    def _csv_sections(path, variant: str, target=None):
        """``parts_csv_sections`` for one parts CSV, and how its parts matched
        ``target`` (the parts table the data's part ids come from, when that
        isn't the CSV: see ``_assigned_parts``).

        With a ``target``, each row's part id becomes the build's id of the
        part at the same X/Y (``match_parts_by_position``): the CSV keeps
        QuantAM's names (``Part(2)`` ... ``Part(16)`` when ``Part(1)`` was
        deleted), the .dhxml numbers the same parts ``1`` ... ``15``, so
        matching by name would give each part its neighbour's values. Rows of
        CSV parts at no build part are dropped (and reported)."""
        import polars as pl

        from ohpal.ampm.parts import (
            SECTION_PARENT,
            QuantAMParts,
            match_parts_by_position,
        )

        qp = QuantAMParts.from_path(path)
        report = {"matched": 0, "unmatched": [], "contested": []}
        to_build = None
        if target is not None:
            try:
                mapping, unmatched, contested = match_parts_by_position(
                    qp.parent_parts(), target)
            except Exception:  # noqa: BLE001 - no usable positions: by name
                mapping = None
            if mapping is not None:
                to_build = mapping
                report = {"matched": len(mapping), "unmatched": unmatched,
                          "contested": contested}
        try:  # instance number -> the grid's part id
            ids = qp.part_ids_by_instance().rename(
                {"Sr. No.": "_inst", "part_id": "_pid"})
        except Exception:  # noqa: BLE001 — no usable Parent Parts: bare names
            ids = None
        out = []
        for name in qp.section_names:
            if name == SECTION_PARENT:
                continue  # internal: the parts' index, not data to import
            df = qp[name]
            if "Source Index" not in df.columns:
                continue
            data_cols = [c for c in df.columns
                         if c not in ("Sr. No.", "Source Index")]
            if not data_cols:
                continue
            body = df
            if "Sr. No." in df.columns:
                sr = df["Sr. No."].cast(pl.Utf8)
                body = df.filter(sr.str.ends_with(f".{variant}"))
            bare = pl.col("Source Index").cast(pl.Utf8)
            if ids is not None and "Sr. No." in body.columns:
                body = (
                    body.with_columns(
                        pl.col("Sr. No.").cast(pl.Utf8).str.split(".")
                        .list.first().cast(pl.Int64, strict=False).alias("_inst"))
                    .join(ids, on="_inst", how="left", maintain_order="left")
                    .with_columns(pl.coalesce(pl.col("_pid"), bare).alias("part_id"))
                )
            else:
                body = body.with_columns(bare.alias("part_id"))
            if to_build is not None:  # the build's id of the part at that place
                body = body.with_columns(
                    pl.col("part_id").cast(pl.Utf8)
                    .replace_strict(to_build, default=None, return_dtype=pl.Utf8)
                ).filter(pl.col("part_id").is_not_null())
            out.append((name, body.select(["part_id", *data_cols])))
        return out, report

    def rename_error(self, old: str, new: str) -> str | None:
        """Validate a rename without mutating — lets the window pre-check before
        it touches the grid layout. Returns an error message, or None."""
        old, new = (old or "").strip(), (new or "").strip()
        if not new:
            return "Give the column a name."
        if new == old:
            return "That's already the column's name."
        current = self.current_columns()
        if old not in current:
            return f"Column {old!r} isn't in the grid."
        if new in current or new in self.session.removed:
            return f"A column named {new!r} already exists."
        return None

    def rename_column(self, old: str, new: str) -> str | None:
        """Rename a column everywhere: the renames map (source columns) or the
        derivation name (derived columns), plus every ``[old]`` reference in
        derivations and filters, and the removed list. Returns error / None.

        The caller (window) also rewrites open plot specs and the grid layout,
        then persists — this method owns only controller-side state.
        """
        old, new = (old or "").strip(), (new or "").strip()
        err = self.rename_error(old, new)
        if err:
            return err
        derived = {d["name"] for d in self.session.derivations}
        if old not in derived:
            # Source column: record the remap keyed by the original datastore
            # name, composing with any earlier rename of the same column.
            self.session.renames[self._original_source_name(old)] = new
        self.session.derivations = colref.rename_derivations(
            self.session.derivations, old, new)
        self._filter = colref.rename_filters(self._filter, old, new)
        self.session.removed = colref.rename_names(self.session.removed, old, new)
        self._refresh_derived()
        return None

    # -- masking (drop points outside the STL layer polygons) ----------
    _MASK_COLS = ("Demand X", "Demand Y", "layer")

    def apply_mask(self) -> bool:
        """Whether the Apply-mask toggle is active for this build (persisted)."""
        return self._apply_mask

    def available_layers(self) -> list[int]:
        """Layers the grid can actually show. Normally every cached layer; with
        masking on and the mask built, only the layers the part occupies — the
        rest are entirely masked away, so they'd show an empty grid. The layer
        selector is bound to this, so stepping/typing can't land on an empty
        layer. Falls back to all layers if the mask left nothing (never lock the
        user out)."""
        store = self.session.store
        if store is None:
            return []
        layers = list(store.layers)
        if self._apply_mask and self._mask_geom is not None:
            keep = {int(k) for k in self._mask_geom}
            masked = [L for L in layers if L in keep]
            if masked:
                return masked
        return layers

    def _landing_layer(self, store=None) -> int:
        """The layer the Data tab opens on: the lowest available layer that is
        already in the DataStore — never layer 1 by default, which may be masked
        away or not built. Falls back to the lowest available layer if none of
        them is cached yet."""
        store = store or self.session.store
        avail = self.available_layers() or list(store.layers)
        present = store.cached_layers()
        for layer in avail:
            if layer in present:
                return layer
        return avail[0]

    def _mask(self, df):
        """Drop rows outside the STL layer mask, when masking is active and the
        mask is built. Uses the raw source columns, so this runs before rename.
        A no-op when the toggle is off, the mask isn't built yet, or the frame
        lacks the geometry columns (never let masking break the grid)."""
        return _masked(df, self._mask_geom if self._apply_mask else None)

    def _ensure_mask(self) -> None:
        """Start an off-thread mask build if masking is on and the held mask is
        missing or stale. A no-op when masking is off (clears the held mask), the
        build has no STL, or a matching mask is already built/building."""
        store = self.session.store
        if not self._apply_mask or store is None:
            self._mask_geom = None
            self._mask_key = None
            return
        if stackbuild.is_stack(store):
            self._ensure_stack_mask(store)
            return
        stl = (self._config or {}).get("STL")
        if not stl:
            # Nothing to mask with — treat masking as off for this build.
            self._apply_mask = False
            self._mask_geom = None
            self._mask_key = None
            return
        layers = tuple(store.layers)
        thickness = self.session.layer_thickness
        key = (str(stl), layers, thickness)
        if self._mask_geom is not None and self._mask_key == key:
            return  # already built for these inputs
        if self._mask_thread is not None:
            return  # a build is already running
        cache_path = Path(store.cache_dir) / "mask.pkl"
        self._start_mask(stl, list(layers), thickness, cache_path, key)

    def _ensure_stack_mask(self, store) -> None:
        """A stacked build's mask: each step's STL sliced at its own layers
        and thickness, keyed by stacked layer (every step needs an STL)."""
        jobs = stackbuild.mask_jobs(store)
        if not jobs:
            self._apply_mask = False
            self._mask_geom = None
            self._mask_key = None
            return
        key = ("stack", tuple((str(j[0]), j[4]) for j in jobs),
               tuple(store.layers))
        if self._mask_geom is not None and self._mask_key == key:
            return
        if self._mask_thread is not None:
            return
        self._start_mask(None, [], 0.0, None, key, jobs=jobs)

    def _start_mask(self, stl, layers, thickness, cache_path, key,
                    jobs=None) -> None:
        from .workers import MaskWorker

        thread = QThread(self)
        worker = MaskWorker(
            stl, layers, layer_thickness=thickness, cache_path=cache_path,
            jobs=jobs)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(lambda m, k=key: self._on_mask_done(m, k))
        worker.error.connect(self._on_mask_error)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_mask_thread)
        self._mask_thread, self._mask_worker = thread, worker
        self._window.set_status("Building mask…")
        thread.start()

    def _on_mask_done(self, mask, key) -> None:
        self._mask_geom = mask
        self._mask_key = key
        # Re-bind the layer selector to the masked layers, then make sure the
        # grid is on a layer that actually has data: if the current layer was
        # masked away entirely, re-query the first masked layer (which also
        # re-shapes it); otherwise re-shape the current one in place.
        try:
            self._window.refresh_data_layers()
        except Exception:  # noqa: BLE001
            pass
        avail = self.available_layers()
        cur = self.session.current_layer
        if avail and cur is not None and cur not in avail:
            self.show_layer(self._landing_layer())
        else:
            self.refresh_grid()
        try:
            self._window._reshape_plots()
        except Exception:  # noqa: BLE001
            pass
        n = len(mask) if mask else 0
        store = self.session.store
        total = len(store.layers) if store is not None else n
        self._window.set_status(
            f"Mask ready: part outlines on {n:,} of {total:,} layers.")

    def _on_mask_error(self, message: str) -> None:
        self._mask_geom = None
        self._mask_key = None
        self._window.set_status("Mask build failed — showing unmasked data.")

    def _clear_mask_thread(self) -> None:
        self._mask_thread = None
        self._mask_worker = None

    # -- correction (MeltVIEW melt-pool XY-bias) ------------------------
    def load_columns(self) -> list[str]:
        """The source columns this build loads (persisted); [] means all."""
        return list(self._columns or [])

    def correction(self) -> dict:
        """The correction recipe for this build (persisted). ``on``=False / {} is
        off; else keys machine/column/mode/output."""
        return dict(self._correction)

    def _correction_new_column(self) -> str | None:
        """Display name of the correction's *new* output column, when correction
        is on in new-column mode — so it can be listed as a first-class column
        (renameable / derivable). None for off or override mode."""
        c = self._correction
        if not c.get("on") or c.get("mode") == "override":
            return None
        out = (c.get("output") or "").strip() or f"{_CORR_SOURCE} corrected"
        return self.session.renames.get(out, out)

    def _correct(self, df):
        """Apply the MeltVIEW melt-pool XY-bias correction, adding a new column or
        overriding the source column. Uses the raw source columns, so this runs
        before rename. A no-op when correction is off or the required inputs
        aren't loaded (never let correction break shaping)."""
        return _corrected(df, self._correction)

    def _shape(self, df):
        return _shape_with(df, self._shape_state())

    def _shape_state(self, copy_state: bool = False) -> dict:
        """What shaping reads: the live state, or (``copy_state``) a copy that
        later changes leave alone, for shaping on another thread."""
        import copy

        state = {
            "mask": self._mask_geom if self._apply_mask else None,
            "excluded": sorted(self._excluded_parts or ()),
            "correction": self._correction,
            "renames": self.session.renames,
            "derivations": self.session.derivations,
            "removed": self.session.removed,
        }
        if copy_state:
            state = {k: (v if k == "mask" else copy.deepcopy(v))
                     for k, v in state.items()}
        return state

    def shaper(self):
        """A function shaping a frame as the grid is shaped now, rows filtered
        by the current filters, unaffected by later changes: for shaping a
        big query off the UI thread (the Data tab's DBSCAN)."""
        state = self._shape_state(copy_state=True)
        filters = list(self._filter)
        return lambda df: derive.filter_rows(_shape_with(df, state), filters)

    def add_derivation(
        self, name: str, expr_text: str, group: str = "", *, overwrite: bool = False
    ) -> str | None:
        """Register a derived column and refresh the grid.

        ``group`` (optional) is a column to aggregate within. ``overwrite`` lets
        the formula target an existing column: a source column is shadowed by a
        same-named formula (reversible by removing the derivation), and an
        existing derived column has its definition replaced in place. Returns an
        error message, or None on success.
        """
        derived_names = [d["name"] for d in self.session.derivations]
        names = self._derivable_columns()  # renamed source cols + derived names
        if name in names and not overwrite:
            return f"A column named {name!r} already exists."
        try:
            # Compile against all names; for overwrite the target is in scope, so
            # a self-referential formula (e.g. `[x] / 365` onto `x`) is allowed.
            derive.compile_expr(expr_text, names)
        except derive.DeriveError as exc:
            return str(exc)
        entry = {"kind": "formula", "name": name, "expr": expr_text, "group": group}
        if overwrite and name in derived_names:
            for i, d in enumerate(self.session.derivations):
                if d["name"] == name:
                    self.session.derivations[i] = entry  # replace definition
                    break
        else:
            self.session.derivations.append(entry)  # new, or shadow a source col
        self._refresh_derived()
        return None

    def add_label_derivation(
        self, name: str, rules: list[dict], default: str = ""
    ) -> str | None:
        """Register a label column from if/elif/else rules. Returns error/None."""
        names = self._derivable_columns()  # renamed source cols + derived names
        if name in names:
            return f"A column named {name!r} already exists."
        if not rules:
            return "Add at least one rule."
        for rule in rules:
            try:
                derive.compile_predicate(rule["cond"], names)
            except derive.DeriveError as exc:
                return str(exc)
        self.session.derivations.append(
            {"kind": "label", "name": name, "rules": rules, "default": default}
        )
        self._refresh_derived()
        return None

    def add_join_derivation(
        self, name: str, key: str, mapping: dict, dtype: str = "f64"
    ) -> str | None:
        """Register an Excel-imported column: a key->value map left-joined onto
        the grid on ``key``. ``mapping`` is pre-normalised (canonical string
        keys). Returns an error message, or None on success."""
        names = self._derivable_columns()  # renamed source cols + derived names
        if name in names:
            return f"A column named {name!r} already exists."
        # The key may be a source column or an already-derived one (the join is
        # appended last, so earlier derivations are in scope at join time).
        if self._base_df is not None and key not in names:
            return f"Key column {key!r} isn't in this build."
        if not mapping:
            return "No key/value rows to import."
        self.session.derivations.append(
            {"kind": "join", "name": name, "key": key,
             "map": dict(mapping), "dtype": dtype}
        )
        self._refresh_derived()
        return None

    # -- remove / restore columns --------------------------------------
    def remove_columns(self, names: list[str]) -> list[str]:
        """Remove columns from the view. A derived/label column has its
        derivation deleted; a source column is projected out of every result.
        Required columns can't be removed. Returns the names that were blocked.
        """
        deriv_names = {d["name"] for d in self.session.derivations}
        # Source columns by their current (possibly renamed) display name, since
        # names here come from the grid and removed entries are dropped after the
        # rename remap in _shape.
        base_cols = set()
        if self._base_df is not None:
            base_cols = {self.session.renames.get(c, c)
                         for c in self._base_df.columns}
        blocked, changed = [], False
        for n in names:
            if n in deriv_names:
                self.session.derivations = [
                    d for d in self.session.derivations if d["name"] != n
                ]
                changed = True
            elif self._original_source_name(n) in REQUIRED_COLUMNS:
                blocked.append(n)  # guard the original even if it was renamed
            elif n in base_cols and n not in self.session.removed:
                self.session.removed.append(n)
                changed = True
        if changed:
            self._refresh_derived()
        return blocked

    def restore_column(self, name: str) -> None:
        if name in self.session.removed:
            self.session.removed.remove(name)
            self._refresh_derived()

    def _refresh_derived(self) -> None:
        if self._base_df is None or self.session.result is None:
            return
        self._publish_grid(self.session.result.layers)

    def _on_cache_finished(self, store) -> None:
        # Cache built — show the first layer that carries data. With a cached
        # mask already in hand this is the first masked layer; otherwise the
        # first layer, and _on_mask_done re-lands once the mask arrives.
        if stackbuild.is_stack(store):
            store.forget_times()  # Build time from the layers just built
        first = self._landing_layer(store)
        self._busy = False
        self._request((first, first), self._deliver_grid, f"layer {first}",
                      coalesce=True)
        self._start_dbscan_if_wanted(store)

    # -- DBSCAN part assignment (long-running, its own thread) ----------
    def _start_dbscan_if_wanted(self, store) -> None:
        if not self._dbscan_wanted or self._dbscan_thread is not None:
            return  # nothing asked for / one is running (retried when it ends)
        present = store.cached_layers()
        layers = [L for L in store.layers if L in present]
        if not layers:
            return
        mode, self._dbscan_wanted = self._dbscan_wanted, None
        from .workers import DbscanWorker

        thread = QThread(self)
        worker = DbscanWorker(
            store, self._config, layers,
            thickness=self.session.layer_thickness, force=(mode == "force"))
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(
            lambda text: self._window.set_background_job(
                f"DBSCAN part assignment: {text}…", self.cancel_dbscan))
        worker.finished.connect(lambda res, s=store: self._on_dbscan_done(s, res))
        worker.error.connect(lambda msg, s=store: self._on_dbscan_error(s, msg))
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_dbscan)
        self._dbscan_thread, self._dbscan_worker = thread, worker
        self._window.set_background_job(
            "DBSCAN part assignment: starting…", self.cancel_dbscan)
        thread.start()

    def _clear_dbscan(self) -> None:
        self._dbscan_thread = None
        self._dbscan_worker = None
        self._window.set_background_job(None)
        # Another build asked for DBSCAN while that one was running.
        if self._dbscan_wanted and self.session.store is not None:
            self._start_dbscan_if_wanted(self.session.store)

    def cancel_dbscan(self) -> None:
        """Stop a running DBSCAN part assignment (after a confirmation: the
        work so far is lost)."""
        worker = self._dbscan_worker
        if worker is None:
            return
        if not _ask(self._window, "Stop DBSCAN?",
                    "The clustering done so far is lost, and the build stays "
                    "without a part column. You can run it again by rebuilding "
                    "the DataStore with DBSCAN.",
                    ok_text="Stop", cancel_text="Keep running"):
            return
        try:
            worker.cancel()
        except RuntimeError:  # already gone: it finished meanwhile
            return
        self._window.set_background_job("DBSCAN part assignment: stopping…")

    def _on_dbscan_done(self, store, result) -> None:
        if store is not self.session.store:
            return  # the build changed while it ran — the labels aren't ours
        if result is None:  # cancelled
            self._window.set_status(
                "DBSCAN part assignment cancelled: no part column.")
            return
        labels, info = result
        store.set_part_assignment(labels, method="labels")
        self._part_ids = {
            derive.norm_key(v) for v in labels["part_id"].unique().to_list()
            if v is not None}
        share = info.get("n_labelled", 0) / max(1, info.get("n_points", 1))
        note = (
            f"DBSCAN assigned {info.get('n_parts', 0)} parts "
            f"({share:.0%} of points)"
            + (" — read from this build's saved result." if info.get("from_cache")
               else "."))
        self._window.set_status(note)

        def deliver(result) -> None:
            self._deliver_grid(result)
            # The reload's own "Loaded layer" line would hide the outcome.
            self._window.set_status(note, log=False)

        # part_id is attached by the query, so fetch the grid's layer again.
        cur = self.session.current_layer
        layer = cur if cur is not None else self._landing_layer(store)
        self._request((layer, layer), deliver, f"layer {layer}", coalesce=True)

    # -- the Data tab's DBSCAN: a cluster column (its own thread) ---------
    def cluster_running(self) -> bool:
        return self._cluster_thread is not None

    def start_summary(self, keys, numeric=(), text=(), *, layers=None, on_done,
                      on_error=None, on_progress=None, filters=None, collect=(),
                      cache: bool = True, state: dict | None = None):
        """Summarise the rows the grid's shaping and filters keep, per group of
        ``keys`` (display names), one layer at a time on its own thread
        (``workers.SummaryWorker``): ``numeric`` / ``text`` columns as
        ``partsummary`` does, calculated columns aggregating across layers
        over the whole span (``spanshape``). ``layers``: None (every layer)
        or (lo, hi); only built layers are read, the rest listed in the
        result's ``unbuilt``. ``filters``: these instead of the grid's (a
        plot's own). ``collect``: columns gathered whole (the result's
        ``values``). The shaping is a snapshot: later changes don't reach a
        running job. ``cache``: numbers kept from an earlier pass are used, and
        new ones kept (``partcache``; never with ``collect``). ``state``: a
        shaping snapshot (``_shape_state(copy_state=True)``) to use instead of
        the live one (a macro's step, run as the data stood then).

        Calls ``on_done(result)`` (a ``spanshape.Result``; None when
        cancelled), ``on_error(message)``, ``on_progress(done, total)``.
        Returns a ``SummaryJob`` (``cancel()``), or an error message."""
        from .workers import SummaryWorker

        job = self._span_job({*keys, *numeric, *text, *collect}, layers, filters, state)
        if isinstance(job, str):
            return job
        store, read, unbuilt, state, filters, span, layer, columns, shaper = job
        spec = (self._summary_cache(store, state, filters, span)
                if cache and not collect else None)
        worker = SummaryWorker(store, read, columns=columns, shaper=shaper, keys=keys,
                               numeric=numeric, text=text, layer=layer, unbuilt=unbuilt,
                               collect=collect, cache=spec)
        return self._run_job(store, worker, on_done, on_error, on_progress)

    def start_rows_export(self, columns, *, path, layers=None, filters=None,
                          state: dict | None = None, on_done, on_error=None,
                          on_progress=None):
        """Export to Excel ▸ Rows: ``columns`` (display names) of the rows the
        shaping and ``filters`` keep, over ``layers`` (None: every layer, or
        (lo, hi)), into the workbook ``path`` a layer at a time on its own
        thread (``workers.RowsExportWorker``). As ``start_summary``: built
        layers only, ``state`` a shaping snapshot, ``on_done`` gets None when
        cancelled. Returns the job, or an error message."""
        from .workers import RowsExportWorker

        job = self._span_job(set(columns), layers, filters, state)
        if isinstance(job, str):
            return job
        store, read, unbuilt, state, filters, _span, _layer, src, shaper = job
        worker = RowsExportWorker(store, read, columns=src, shaper=shaper,
                                  out_columns=list(columns), path=path, unbuilt=unbuilt)
        return self._run_job(store, worker, on_done, on_error, on_progress)

    def layer_row_counts(self) -> dict | None:
        """Rows in each built layer (from its file's metadata; remembered
        while the file is unchanged). None without a build."""
        import polars as pl

        from . import partcache

        store = self.session.store
        if store is None:
            return None
        memo = getattr(self, "_row_counts", None)
        if memo is None or memo[0] is not store:
            memo = self._row_counts = (store, {})
        out = {}
        for lay in sorted(store.cached_layers()):
            path = partcache.layer_path(store, lay)
            stamp = partcache.file_stamp(path) if path is not None else None
            if stamp is None:
                continue
            hit = memo[1].get(lay)
            if hit is None or hit[0] != stamp:
                n = pl.scan_parquet(str(path), glob=False).select(pl.len()).collect().item()
                hit = memo[1][lay] = (stamp, int(n))
            out[lay] = hit[1]
        return out

    def _span_job(self, wanted: set, layers, filters, state):
        """What a job over a span of layers needs: (store, the built layers to
        read, the unbuilt ones, the shaping snapshot, the filters, the span,
        the layer column's name, the source columns to query, a
        ``spanshape.SpanShaper``), or an error message."""
        from . import plotneeds
        from .spanshape import SpanShaper

        store = self.session.store
        if store is None:
            return "Open a build first."
        lo, hi = (layers if layers is not None else (None, None))
        span = [L for L in store.layers
                if (lo is None or L >= lo) and (hi is None or L <= hi)]
        built = set(store.cached_layers())
        read = [L for L in span if L in built]
        unbuilt = [L for L in span if L not in built]
        if state is None:
            state = self._shape_state(copy_state=True)
            filters = list(self._filter if filters is None else filters)
        else:
            filters = list(state.get("filters", self._filter) if filters is None
                           else filters)
        renames = state["renames"]
        layer = renames.get("layer", "layer")
        need = plotneeds.depends_on({*wanted, layer},
                                    derivations=state["derivations"], filters=filters)
        if renames.get("part_id", "part_id") in need:
            need.add("part_id")
        if state["excluded"]:
            need.add(renames.get("part_id", "part_id"))
        loaded = self._query_columns(store)
        columns = plotneeds.sources_for(
            need, derivations=state["derivations"], renames=renames,
            available=loaded if loaded is not None else store.columns,
            extra=self.pipeline_columns())
        # Only the calculations the job's columns and filters are made from
        # (an import or formula nothing here reads is left out: each one costs
        # a pass over every row of every layer).
        calcs = [d for d in state["derivations"] if d.get("name") in need]
        shaper = SpanShaper(lambda df, st=state: _base_with(df, st), calcs,
                            renames, state["removed"], filters)
        return store, read, unbuilt, state, filters, span, layer, columns, shaper

    def _run_job(self, store, worker, on_done, on_error, on_progress):
        """Run ``worker`` (progress / finished / error signals, ``cancel()``)
        on its own thread as a ``SummaryJob``."""
        thread = QThread(self)
        worker.moveToThread(thread)
        job = SummaryJob(thread, worker)
        thread.started.connect(worker.run)
        if on_progress is not None:
            worker.progress.connect(on_progress)

        def done(result) -> None:
            job.finished = True
            if store is self.session.store:
                on_done(result)

        def failed(message: str) -> None:
            job.finished = True
            if on_error is not None and store is self.session.store:
                on_error(message)

        worker.finished.connect(done)
        worker.error.connect(failed)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda j=job: self._summary_jobs.discard(j))
        self._summary_jobs.add(job)
        thread.start()
        return job

    def _summary_cache(self, store, state: dict, filters: list, span: list):
        """A ``partcache.CacheSpec`` for a summary job: the build's
        ``<cache>/parts``, each layer's file stamp, and everything else the
        numbers depend on (None while the mask is still being made: those
        rows aren't the masked ones yet)."""
        from . import partcache

        if self._apply_mask and state["mask"] is None:
            return None
        try:
            root = Path(store.cache_dir) / "parts"
        except Exception:  # noqa: BLE001 - a store without a cache folder
            return None
        cfg = self._config or {}
        steps = list(getattr(store, "steps", None) or [])
        stls = [cfg.get("STL")] + [s.config.get("STL") for s in steps]
        mask = None
        if state["mask"] is not None:
            mask = {"key": repr(self._mask_key),
                    "stl": [partcache.file_stamp(p) if p else None for p in stls]}
        recipe = {"parts": partcache.parts_fingerprint(store),
                  "excluded": state["excluded"], "correction": state["correction"],
                  "mask": mask}
        context = {"derivations": state["derivations"], "filters": filters,
                   "renames": state["renames"], "recipe": recipe, "span": span}
        return partcache.CacheSpec(partcache.PartCache(root),
                                   lambda lay, st=store: partcache.layer_stamp(st, lay),
                                   context)

    def clear_part_cache(self) -> None:
        """Forget the kept per-part numbers of the open build (a rebuild)."""
        from . import partcache

        store = self.session.store
        if store is not None:
            partcache.PartCache(Path(store.cache_dir) / "parts").clear()

    def cluster_layers(self) -> list[int]:
        """The layers a cluster run reads: every built one."""
        store = self.session.store
        if store is None:
            return []
        present = store.cached_layers()
        return [L for L in store.layers if L in present]

    def cluster_position_columns(self) -> dict:
        """Source name -> this build's (display) name of the columns a
        position clustering reads (and the keys a cluster column joins on)."""
        r = self.session.renames
        return {c: r.get(c, c) for c in
                ("layer", "Start time", "Demand X", "Demand Y", "Z")}

    def start_cluster(self, settings: dict, *, on_done, on_error,
                      on_progress=None) -> str | None:
        """Start the Data tab's DBSCAN with ``settings`` (``name``,
        ``position``, ``eps_xy``, ``eps_z``, ``features`` as ``[[column,
        radius], ...]``, ``min_samples``) on the rows the filters keep now, in
        every built layer. Calls ``on_done(path, info)`` (``path`` the labels
        file; None, None when cancelled) or ``on_error(message)``; returns an
        error message instead when it cannot start."""
        import time

        from . import plotneeds
        from .workers import ClusterWorker

        store = self.session.store
        if store is None:
            return "Open a build first."
        if self._cluster_thread is not None:
            return "A DBSCAN run is already going: wait for it, or cancel it."
        if self._dbscan_thread is not None:
            return ("DBSCAN part assignment is running: wait for it to "
                    "finish first.")
        layers = self.cluster_layers()
        if not layers:
            return "No layers are built yet."
        names = self.cluster_position_columns()
        if not settings.get("position"):
            names = {k: names[k] for k in ("layer", "Start time")}
        features = [(c, float(r)) for c, r in settings.get("features") or []]
        # The source columns to read: what it clusters on and what the
        # filters read, followed back through the calculated columns.
        need = set(names.values()) | {c for c, _r in features}
        for cond in self._filter:
            need |= plotneeds.refs(cond)
        for d in reversed(self.session.derivations):
            if d.get("name") in need:
                need |= plotneeds.derivation_refs(d)
        original = {new: old for old, new in self.session.renames.items()}
        made = {d.get("name") for d in self.session.derivations}
        cols = {original.get(c, c) for c in need if c not in made}
        cols |= set(self.pipeline_columns())
        if self._excluded_parts:
            cols.add("part_id")
        cols = sorted(c for c in cols if c in set(store.columns))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        slug = re.sub(r"[^A-Za-z0-9]+", "-", settings.get("name") or "cluster")
        out_path = Path(store.cache_dir) / "clusters" / f"{slug.strip('-')}-{stamp}.parquet"
        cfg = self._config or {}
        params = {
            "position": bool(settings.get("position")),
            "eps_xy": float(settings.get("eps_xy") or 0.3),
            "eps_z": float(settings.get("eps_z") or 0.06),
            "min_samples": int(settings.get("min_samples") or 10),
            "layers_per_chunk": int(settings.get("layers_per_chunk")
                                    or cfg.get("LAYERS_PER_CHUNK", 11)),
            "overlap_layers": (settings.get("overlap_layers")
                               if "layers_per_chunk" in settings
                               else cfg.get("OVERLAP_LAYERS")),
            "layer_thickness": self.layer_thickness(),
        }
        thread = QThread(self)
        worker = ClusterWorker(
            store, layers, columns=cols or None, shape=self.shaper(),
            names={job: shown for job, shown in names.items()},
            features=features, params=params, out_path=out_path)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        label = f"DBSCAN '{settings.get('name')}'"
        worker.progress.connect(
            lambda text: self._window.set_background_job(
                f"{label}: {text}…", self.cancel_cluster))
        if on_progress is not None:
            worker.progress.connect(on_progress)

        def done(result) -> None:
            if store is not self.session.store:
                return  # the build changed meanwhile: not ours any more
            if result is None:
                on_done(None, None)
            else:
                on_done(*result)

        def failed(message: str) -> None:
            if store is self.session.store:
                on_error(message)

        worker.finished.connect(done)
        worker.error.connect(failed)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        release_after(thread, worker)  # not deleteLater: see workers
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_cluster)
        self._cluster_thread, self._cluster_worker = thread, worker
        self._window.set_background_job(f"{label}: starting…", self.cancel_cluster)
        thread.start()
        return None

    def _clear_cluster(self) -> None:
        self._cluster_thread = None
        self._cluster_worker = None
        self._window.set_background_job(None)

    def cancel_cluster(self, ask: bool = True) -> None:
        """Stop a running Data-tab DBSCAN (the work so far is lost)."""
        worker = self._cluster_worker
        if worker is None:
            return
        if ask and not _ask(self._window, "Stop DBSCAN?",
                            "The clustering done so far is lost, and no "
                            "cluster column is added.",
                            ok_text="Stop", cancel_text="Keep running"):
            return
        try:
            worker.cancel()
        except RuntimeError:  # already gone: it finished meanwhile
            return
        self._window.set_background_job("DBSCAN: stopping…")

    def add_cluster_derivation(self, name: str, path, settings: dict) -> str | None:
        """Add a cluster column from a finished run's labels file. Returns an
        error message, or None."""
        import json

        names = self._derivable_columns()
        if name in names:
            return f"A column named {name!r} already exists."
        path = Path(path)
        try:
            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "The clustering result could not be read."
        info = meta.get("info") or {}
        self.session.derivations.append({
            "kind": "cluster", "name": name, "file": str(path),
            "n": int(info.get("n_clusters") or 0),
            "settings": dict(settings), "info": info,
        })
        self._refresh_derived()
        return None

    def _on_dbscan_error(self, store, message: str) -> None:
        if store is not self.session.store:
            return
        self._window.set_status("DBSCAN part assignment failed — no part column.")
        _tell(self._window, "DBSCAN part assignment failed", message)

    def _on_worker_error(self, message: str) -> None:
        self._busy = False
        self._current = None
        self.session.fail(message)
        self._start_next()  # don't strand the queue on one failure

    def _clear_thread(self, thread: QThread) -> None:
        if self._thread is thread:
            self._thread = None
            self._worker = None

    # -- shutdown ------------------------------------------------------
    def running_jobs(self) -> list[str]:
        """Long work a Close would stop, for the question asked first."""
        from .workers import CacheWorker

        jobs = []
        if self._busy and isinstance(self._worker, CacheWorker):
            jobs.append("the DataStore build")
        if self._dbscan_worker is not None:
            jobs.append("DBSCAN part assignment")
        if self._cluster_worker is not None:
            jobs.append("DBSCAN clusters")
        return jobs

    def side_job_running(self) -> bool:
        """A Parts table is being written (it can't be stopped midway)."""
        return self._side_thread is not None

    def threads_running(self) -> bool:
        """Any worker thread still running (after ``shutdown``, one that is
        finishing its current step)."""
        jobs = [j.thread for j in list(self._summary_jobs)]
        for thread in (self._thread, self._mask_thread, self._side_thread,
                       self._dbscan_thread, self._cluster_thread, *jobs):
            try:
                if thread is not None and thread.isRunning():
                    return True
            except RuntimeError:  # already deleted: finished
                continue
        return False

    def shutdown(self) -> None:
        """Stop any running worker thread. Safe to call at any moment: a thread
        that has just finished deletes its Qt objects before our references are
        cleared, and touching one then raises RuntimeError — which, raised from
        the window's closeEvent, would abort the app on exit."""
        try:
            if self._worker is not None and hasattr(self._worker, "cancel"):
                self._worker.cancel()
        except RuntimeError:  # worker already deleted
            pass
        for thread in (self._thread, self._mask_thread, self._side_thread):
            if thread is None:
                continue
            try:
                thread.quit()
                thread.wait(3000)
            except RuntimeError:  # thread already deleted
                pass
        # A clustering run may have minutes to go: its process is ended at once
        # (its result is cached only at the very end, so nothing half-written
        # is left behind), and its thread then returns.
        for worker, thread in ((self._dbscan_worker, self._dbscan_thread),
                               (self._cluster_worker, self._cluster_thread)):
            try:
                if worker is not None:
                    worker.cancel()
                if thread is not None:
                    thread.quit()
                    # Still reading the points (one uninterruptible call):
                    # last resort, as before, so the app can close.
                    if not thread.wait(8000):
                        thread.terminate()
                        thread.wait(2000)
            except RuntimeError:
                pass
        # Summaries stop between layers: at most one layer's read to wait for.
        for job in list(self._summary_jobs):
            job.cancel()
            try:
                job.thread.quit()
                job.thread.wait(8000)
            except RuntimeError:
                pass


class SummaryJob:
    """A running ``start_summary``: ``cancel()`` stops it after the layer it
    is on (its ``on_done`` then gets None); ``finished`` once it has
    reported."""

    def __init__(self, thread, worker) -> None:
        self.thread, self.worker = thread, worker
        self.finished = False

    def cancel(self) -> None:
        try:
            self.worker.cancel()
        except RuntimeError:  # already gone: it finished meanwhile
            pass


def _size_text(size: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.1f} TB"


_CONFIG_KEYS = {"SOURCE": "source", "STL": "stl", "PARTS_CSV": "parts_csv",
                "DHXML": "dhxml"}


def write_config_path(build_root, key: str, path) -> None:
    """Set one ``[paths]`` entry of the build's config.toml (``key``: SOURCE,
    STL, PARTS_CSV or DHXML), leaving the rest of the file as it is. A path
    inside the build folder is written relative to it, as create_config does."""
    import json

    root = Path(build_root)
    toml = root / "config.toml"
    name = _CONFIG_KEYS[key]
    path = Path(path)
    try:
        value = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        value = path.resolve().as_posix()
    line = f"{name} = {json.dumps(value)}"
    lines = toml.read_text(encoding="utf-8").splitlines() if toml.exists() else []
    start = next((i for i, ln in enumerate(lines)
                  if ln.strip() == "[paths]"), None)
    if start is None:
        lines += ["", "[paths]", line]
    else:
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].lstrip().startswith("[")), len(lines))
        pattern = re.compile(rf"^\s*{name}\s*=")
        at = next((i for i in range(start + 1, end)
                   if pattern.match(lines[i])), None)
        if at is not None:
            lines[at] = line
        else:
            last = max((i for i in range(start + 1, end) if lines[i].strip()),
                       default=start)
            lines.insert(last + 1, line)
    toml.write_text("\n".join(lines) + "\n", encoding="utf-8")


# -- shaping (module level, so a snapshot can run on another thread) ----
_MASK_COLS = ("Demand X", "Demand Y", "layer")


def _masked(df, mask):
    """``df`` less the rows outside ``mask`` (an STL layer mask; None: as is)."""
    if mask is None or any(c not in df.columns for c in _MASK_COLS):
        return df
    try:
        from ohpal.ampm.masking import apply_mask

        return apply_mask(df, mask)
    except Exception:  # noqa: BLE001 - masking must never break shaping
        return df


def _corrected(df, c: dict):
    """``df`` with the melt-pool correction ``c`` applied (when it is on)."""
    if not c.get("on"):
        return df
    if any(col not in df.columns for col in _CORR_INPUTS):
        return df
    if c.get("mode") == "override":
        out = _CORR_SOURCE
    else:
        out = (c.get("output") or "").strip() or f"{_CORR_SOURCE} corrected"
    try:
        from ohpal.ampm.correction import MeltPoolCorrection

        return MeltPoolCorrection().apply(df, output_col=out)
    except Exception:  # noqa: BLE001 - correction must never break shaping
        return df


def _shape_with(df, state: dict):
    """The grid's shaping of ``df`` under ``state`` (``_shape_state``)."""
    df = _base_with(df, state)
    if state["derivations"]:
        df = derive.apply(df, state["derivations"], state["renames"])
    drop = [c for c in state["removed"] if c in df.columns]
    return df.drop(drop) if drop else df


def _base_with(df, state: dict):
    """The grid's shaping before the calculations: mask, part filter,
    correction, renames."""
    # Masking first: drop points outside the STL layer polygons, using the
    # raw source columns ("Demand X"/"Demand Y"/"layer") before any rename.
    df = _masked(df, state["mask"])
    # The Part filter: parts left out of the DataStore (points with no
    # part stay).
    if state["excluded"] and "part_id" in df.columns:
        import polars as pl

        df = df.filter(~pl.col("part_id").is_in(state["excluded"])
                       | pl.col("part_id").is_null())
    # Correction next (still on raw column names): add/override the corrected
    # melt-pool column before rename remaps anything.
    df = _corrected(df, state["correction"])
    # Renames next: a source column reads as its new name through the whole
    # pipeline (derivations, removed, filters, grid, plots).
    renames = state["renames"]
    if renames:
        rmap = {o: n for o, n in renames.items() if o in df.columns and n != o}
        if rmap:
            df = df.rename(rmap)
    return df

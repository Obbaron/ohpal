"""Macros: record a sequence of actions, save it to a file, run it again.

A macro is the list of actions (:mod:`actions` ops + params) committed between
Record and Stop. Three rules make a recording replayable on another build:

- **Columns are stored by their original datastore name.** The app stores
  formulas and filters under *display* names, which differ per build once a
  column is renamed — so every column name / ``[reference]`` in a step is
  translated display -> original when recorded (:func:`canonical`) and
  original -> the target build's display name when run (:func:`resolve`).
  Columns the macro itself creates are not source columns, so they pass
  through by name.
- **Build-specific data is never stored.** A parts-CSV step records only
  *which* columns to import and re-reads the target build's CSV.
  An Excel-import step records the sheet + column headers and asks for the
  file when run; its key/value table is dropped from the file.
- **Showing / hiding a column is a step**; undo/redo themselves are not: an
  undo while recording simply drops the step it undid.
- **Outputs are steps too**: creating a plot, exporting to Excel. They change
  nothing that undo tracks, so an undo never removes them from a recording. A
  plot is stored as it ended up: its type, columns and layer span, plus any
  option changed from the plot toolbar while recording (sort, bins, ...). An
  export stores what to write but not where: it asks for the file when run.
- **Values can be asked for when run.** A step may list fields in ``ask``
  (a filter condition, a formula, a label rule's condition, a layer span);
  running the macro asks for each, with the recorded value filled in.

When a build lacks a column the macro reads, the run offers to map it to one
of the build's columns instead (:func:`missing_columns`, :func:`substitute`).

The file is plain, versioned JSON so it can be read and hand-edited.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QSettings, pyqtSignal

from .settings import app_settings, data_dir

FORMAT = "ampm-macro"
VERSION = 1
FILE_FILTER = "AMPM macro (*.macro.json);;JSON (*.json)"
SUFFIX = ".macro.json"

_BRACKET = re.compile(r"\[([^\[\]]*)\]")

# Which params of each recordable op hold column names. ``names`` are single
# column names, ``lists`` lists of names, ``refs`` DSL strings with [column]
# references, ``rules`` a label's rule list (each rule's "cond" is a DSL
# string), ``nested`` a dict param whose listed keys are column names, ``pairs``
# a list of [column, something] pairs. ``drop`` params never reach the file.
# Ops absent from this table are not recordable.
_SCHEMA: dict[str, dict] = {
    "derive": {"names": ("name", "group", "after"), "refs": ("expr",)},
    "label": {"names": ("name",), "rules": ("rules",)},
    "excel_import": {"names": ("name", "key"), "drop": ("mapping",)},
    "part_calc": {"names": ("signal", "name")},
    # labels: the run's result file, which belongs to the build it ran on
    "cluster": {"names": ("name",), "pairs": ("features",), "drop": ("labels",)},
    "parts_csv_import": {},
    "rename": {"names": ("old",)},  # "new" is the literal new name
    "remove": {"lists": ("names",)},
    "restore": {"names": ("name",)},
    "set_visible": {"names": ("name",)},
    "filter_add": {"refs": ("condition",)},
    "filter_edit": {"refs": ("condition",)},
    "filter_remove": {},
    "filter_remove_last": {},
    "filter_reset": {},
    # outputs (not undoable)
    "plot": {"nested": {"spec": ("x", "y", "z", "color", "group_by", "more_y",
                                 "per", "shape_by", "label_by")}},
    "export_excel": {"names": ("key",), "lists": ("columns",),
                     "pairs": ("values",), "drop": ("path",)},
}
OPS = frozenset(_SCHEMA)


# -- recently used macro files (app-wide, newest first) -----------------
_RECENT_KEY = "macros/recent"
_RECENT_MAX = 8


def _settings() -> QSettings:
    return app_settings()  # the store recents/geometry use


def recent() -> list[str]:
    """Recently saved / run macro files that still exist, newest first."""
    try:
        paths = json.loads(_settings().value(_RECENT_KEY, "[]") or "[]")
    except (ValueError, TypeError):
        return []
    return [p for p in paths if isinstance(p, str) and Path(p).is_file()]


def clear_recent() -> None:
    """Empty the Run menu's Recent list."""
    _settings().remove(_RECENT_KEY)


def remember(path) -> None:
    """Put a macro file at the top of the recent list."""
    path = str(Path(path))
    paths = [path] + [p for p in recent() if p != path]
    _settings().setValue(_RECENT_KEY, json.dumps(paths[:_RECENT_MAX]))


# -- the macro folder: where macros are saved and looked for -------------
_FOLDER_KEY = "macros/folder"
FOLDER_LIST_MAX = 20   # macros from the folder listed on the Run menu


def default_folder() -> Path:
    """``Macros`` in the AMPM folder (``%APPDATA%/AMPM/Macros`` on Windows;
    see ``settings.data_dir``), untouched by reinstalling the app."""
    return data_dir() / "Macros"


def folder() -> Path:
    """The macro folder: the one chosen in Settings, else the default."""
    chosen = _settings().value(_FOLDER_KEY, "") or ""
    return Path(chosen) if chosen else default_folder()


def is_default_folder() -> bool:
    return not (_settings().value(_FOLDER_KEY, "") or "")


def set_folder(path) -> None:
    """Choose the macro folder (None, or the default itself: back to the
    default)."""
    s = _settings()
    if path is None or Path(path) == default_folder():
        s.remove(_FOLDER_KEY)
    else:
        s.setValue(_FOLDER_KEY, str(Path(path)))


def ensure_folder() -> Path | None:
    """The macro folder, created if needed; None when it can't be reached (a
    network share that is offline, a folder without write access)."""
    path = folder()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return path if path.is_dir() else None
    return path


def in_folder(limit: int = FOLDER_LIST_MAX) -> list[str]:
    """The macro files in the macro folder, by name (none if it can't be
    read)."""
    try:
        files = [p for p in folder().iterdir()
                 if p.is_file() and p.name.lower().endswith(SUFFIX)]
    except OSError:
        return []
    files.sort(key=lambda p: macro_name(p).lower())
    return [str(p) for p in files[:limit]]


class MacroError(ValueError):
    """A macro file that can't be read or isn't a valid macro."""


# -- column-name translation ------------------------------------------
def _map_refs(text, mapping: dict) -> str:
    """Rewrite every ``[column]`` token through ``mapping`` in ONE pass (so a
    swap such as A->B, B->A can't chain). Multi-column groups are handled per
    comma-separated token."""
    if not text or not mapping:
        return text

    def sub(m: re.Match) -> str:
        parts = [p.strip() for p in m.group(1).split(",")]
        return "[" + ", ".join(mapping.get(p, p) for p in parts) + "]"

    return _BRACKET.sub(sub, text)


def _map_field(v, mapping: dict):
    """A column name, or a list of them (a spec's ``more_y``), mapped."""
    if isinstance(v, str):
        return mapping.get(v, v)
    if isinstance(v, (list, tuple)):
        return [mapping.get(n, n) if isinstance(n, str) else n for n in v]
    return v


def _translate(op: str, params: dict, mapping: dict) -> dict:
    spec = _SCHEMA[op]
    out = dict(params)
    for key in spec.get("names", ()):
        if isinstance(out.get(key), str):
            out[key] = mapping.get(out[key], out[key])
    for key in spec.get("lists", ()):
        if out.get(key):   # (None: every column)
            out[key] = [mapping.get(n, n) for n in out[key]]
    for key in spec.get("refs", ()):
        if isinstance(out.get(key), str):
            out[key] = _map_refs(out[key], mapping)
    for key in spec.get("rules", ()):
        if key in out:
            out[key] = [
                {**r, "cond": _map_refs(r.get("cond", ""), mapping)}
                for r in out[key]
            ]
    for key, fields in spec.get("nested", {}).items():
        if isinstance(out.get(key), dict):
            out[key] = {k: _map_field(v, mapping) if k in fields else v
                        for k, v in out[key].items()}
    for key in spec.get("pairs", ()):
        if out.get(key):
            out[key] = [[mapping.get(a, a), b] for a, b in out[key]]
    return out


def canonical(op: str, params: dict, renames: dict) -> dict:
    """Step params for the file: display names -> original datastore names.
    ``renames`` is the original -> display map in force when the action ran."""
    inverse = {disp: orig for orig, disp in (renames or {}).items()}
    out = _translate(op, params, inverse)
    for key in _SCHEMA[op].get("drop", ()):  # build-specific data stays out
        out.pop(key, None)
    return out


def resolve(op: str, params: dict, renames: dict) -> dict:
    """Step params for running: original names -> this build's display names."""
    return _translate(op, params, dict(renames or {}))


# -- plain-language step descriptions ---------------------------------
def describe(op: str, p: dict) -> str:
    if op == "derive":
        verb = "Overwrite" if p.get("overwrite") else "Add"
        return f"{verb} column '{p.get('name')}' = {p.get('expr')}"
    if op == "label":
        return (f"Add label column '{p.get('name')}' "
                f"({len(p.get('rules') or [])} rule(s))")
    if op == "excel_import":
        return (f"Import column '{p.get('name')}' from Excel, matched on "
                f"'{p.get('key')}' (asks for the file)")
    if op == "part_calc":
        return (f"Per-part {p.get('reducer')} of '{p.get('signal')}' "
                f"→ '{p.get('name')}'")
    if op == "parts_csv_import":
        items = p.get("items") or []
        shown = ", ".join(f"{s} / {c}" for s, c in items[:3])
        more = f" (+{len(items) - 3} more)" if len(items) > 3 else ""
        return f"Import {len(items)} parts-CSV column(s): {shown}{more}"
    if op == "cluster":
        on = []
        if p.get("position"):
            chunks = ""
            if p.get("layers_per_chunk"):
                chunks = (f", {p['layers_per_chunk']} layers per chunk, overlap "
                          f"{p.get('overlap_layers') or 'auto'}")
            on.append(f"position (XY {p.get('eps_xy')} mm, Z {p.get('eps_z')} mm"
                      f"{chunks})")
        on += [f"'{c}' (radius {r})" for c, r in p.get("features") or []]
        return (f"DBSCAN clusters → column '{p.get('name')}', on "
                f"{' and '.join(on) or 'nothing'}, min samples "
                f"{p.get('min_samples')} (runs the clustering)")
    if op == "rename":
        return f"Rename '{p.get('old')}' to '{p.get('new')}'"
    if op == "remove":
        return f"Remove column(s): {', '.join(p.get('names') or [])}"
    if op == "restore":
        return f"Restore column '{p.get('name')}'"
    if op == "set_visible":
        verb = "Show" if p.get("visible") else "Hide"
        return f"{verb} column '{p.get('name')}'"
    if op == "filter_add":
        return f"Add filter: {p.get('condition')}"
    if op == "filter_edit":
        return f"Change filter {int(p.get('index', 0)) + 1} to: {p.get('condition')}"
    if op == "filter_remove":
        return f"Remove filter {int(p.get('index', 0)) + 1}"
    if op == "filter_remove_last":
        return "Remove the last filter"
    if op == "filter_reset":
        return "Reset all filters"
    if op == "plot":
        s = p.get("spec") or {}
        kind = s.get("kind", "plot")
        if kind == "Histogram":
            what = f"of '{s.get('x')}'"
        elif kind == "KDE":
            what = f"of '{s.get('x')}'"
            if s.get("group_by"):
                what += f", one curve per '{s.get('group_by')}'"
        elif kind == "Violin":
            what = f"of '{s.get('y')}' per '{s.get('x')}'"
        elif kind == "K-Distance Curve":
            dims = "', '".join(c for c in (s.get("x"), s.get("y"), s.get("z")) if c)
            what = f"(k = {s.get('k', 10)}) over '{dims}'"
        elif kind == "Contour":
            what = f"of '{s.get('z')}' over '{s.get('x')}' × '{s.get('y')}'"
        elif kind == "Mean ± SD":
            vals = "', '".join(c for c in (s.get("y"), *(s.get("more_y") or ())) if c)
            what = (f"of '{vals}' against '{s.get('x')}', one point per "
                    f"'{s.get('group_by')}'")
        elif s.get("z"):
            what = f"of '{s.get('x')}' × '{s.get('y')}' × '{s.get('z')}'"
        elif s.get("per"):
            stat = lambda k: (s.get(k) or "mean").replace("sd", "SD").replace("cov", "CoV")
            what = (f"of {stat('y_stat')} '{s.get('y')}' against {stat('x_stat')} "
                    f"'{s.get('x')}', one point per '{s.get('per')}'")
        else:
            what = f"of '{s.get('y')}' against '{s.get('x')}'"
        if s.get("shape_by"):
            what += f", shape by '{s.get('shape_by')}'"
        if s.get("label_by"):
            what += f", labelled by '{s.get('label_by')}'"
        if s.get("x_error"):
            what += ", X error bars"
        if s.get("fit"):
            what += ", trend line"
        if s.get("color"):
            what += f", coloured by '{s.get('color')}'"
        return f"Plot: {kind} {what} ({_span_text(p.get('span'))})"
    if op == "export_excel":
        if p.get("mode") == "summary":
            vals = ", ".join(f"{a} of '{c}'" for c, a in (p.get("values") or [])[:3])
            what = f"summary by '{p.get('key')}': {vals}"
        elif p.get("mode") == "parts":
            if not p.get("summary"):
                return "Export to Excel: the Parts table (asks where to save)"
            what = "the Parts table with summary columns"
        else:
            what = f"{len(p.get('columns') or [])} column(s) of rows"
        return (f"Export to Excel: {what} ({_span_text(p.get('scope'))}; "
                "asks where to save)")
    return op


def _span_text(span) -> str:
    mode, lo, hi = (list(span or []) + [None, None, None])[:3]
    if mode == "all":
        return "all layers"
    if mode == "current":
        return "the layer on screen"
    if mode == "range":
        return f"layers {lo}–{hi}"
    return f"layer {lo}"


# -- the columns a step reads, and substituting them ---------------------
# Names a step creates rather than reads (so they're never "missing").
_CREATES: dict[str, tuple] = {
    "derive": ("name",), "label": ("name",), "excel_import": ("name",),
    "part_calc": ("name",), "cluster": ("name",),
}


def references(op: str, params: dict) -> list[str]:
    """The column names a step reads, in order (no duplicates): what must
    exist on the build for the step to run."""
    spec = _SCHEMA.get(op, {})
    made = set(_CREATES.get(op, ()))
    out: list[str] = []

    def add(name) -> None:
        if isinstance(name, str) and name and name not in out:
            out.append(name)

    def add_refs(text) -> None:
        for m in _BRACKET.finditer(text or ""):
            for part in m.group(1).split(","):
                add(part.strip())

    for key in spec.get("names", ()):
        if key not in made:
            add(params.get(key))
    for key in spec.get("lists", ()):
        for name in params.get(key) or []:
            add(name)
    for key in spec.get("refs", ()):
        add_refs(params.get(key))
    for key in spec.get("rules", ()):
        for rule in params.get(key) or []:
            add_refs(rule.get("cond"))
    for key, fields in spec.get("nested", {}).items():
        nested = params.get(key) or {}
        for f in fields:
            v = nested.get(f)
            for name in (v if isinstance(v, (list, tuple)) else [v]):
                add(name)
    for key in spec.get("pairs", ()):
        for pair in params.get(key) or []:
            add(pair[0] if pair else None)
    return out


def substitute(steps: list[dict], mapping: dict) -> list[dict]:
    """The steps with column names swapped through ``mapping`` (stored name ->
    stored name), for running a macro on a build that names a column
    differently. The steps given are not changed."""
    if not mapping:
        return [dict(s) for s in steps]
    return [{**s, "params": _translate(s["op"], s["params"], mapping)}
            for s in steps]


# -- values asked for when the macro runs --------------------------------
# A step's ``ask`` lists field paths: "condition", "expr", "span", "scope",
# or "rules.<i>.cond" for a label rule.
SPAN_FIELDS = ("span", "scope")


def promptable(op: str, params: dict) -> list[tuple[str, str]]:
    """The fields of a step that can be asked for when run, as
    ``(field, label)``."""
    if op in ("filter_add", "filter_edit"):
        return [("condition", "Filter condition")]
    if op == "derive":
        return [("expr", f"Formula for '{params.get('name')}'")]
    if op == "label":
        rules = params.get("rules") or []
        if len(rules) == 1:
            return [("rules.0.cond", f"Condition for '{params.get('name')}'")]
        return [(f"rules.{i}.cond",
                 f"Condition {i + 1} for '{params.get('name')}'")
                for i in range(len(rules))]
    if op == "plot":
        return [("span", "Layers")]
    if op == "export_excel":
        return [("scope", "Layers")]
    return []


def get_field(params: dict, field: str):
    if field.startswith("rules."):
        _, i, key = field.split(".")
        rules = params.get("rules") or []
        i = int(i)
        return rules[i].get(key) if 0 <= i < len(rules) else None
    return params.get(field)


def set_field(params: dict, field: str, value) -> dict:
    """``params`` with one field replaced (a copy; rules are copied too)."""
    out = dict(params)
    if field.startswith("rules."):
        _, i, key = field.split(".")
        rules = [dict(r) for r in out.get("rules") or []]
        rules[int(i)][key] = value
        out["rules"] = rules
    else:
        out[field] = value
    return out


def asked(step: dict) -> list[tuple[str, str]]:
    """The ``(field, label)`` pairs a step asks for when run."""
    wanted = set(step.get("ask") or [])
    return [(f, lbl) for f, lbl in promptable(step["op"], step["params"])
            if f in wanted]


# -- file I/O -----------------------------------------------------------
def save(path, name: str, steps: list[dict]) -> Path:
    """Write a macro file; returns the path actually written (suffix added)."""
    path = Path(path)
    if path.suffix.lower() != ".json":
        path = path.with_name(path.name + SUFFIX)
    doc = {
        "format": FORMAT,
        "version": VERSION,
        "name": name,
        "created": datetime.now().isoformat(timespec="seconds"),
        "steps": steps,
    }
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def macro_name(path) -> str:
    name = Path(path).name
    for suffix in (SUFFIX, ".json"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name


def load(path) -> tuple[str, list[dict]]:
    """Read + validate a macro file -> ``(name, steps)``. Raises MacroError.

    Only the known, recordable ops are accepted, so a file can never reach
    anything but the actions a user could have performed by hand."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise MacroError(f"Couldn't read the file: {exc}") from exc
    except ValueError as exc:
        raise MacroError(f"The file isn't valid JSON: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise MacroError("This file isn't an AMPM macro.")
    if doc.get("version") != VERSION:
        raise MacroError(
            f"This macro is version {doc.get('version')!r}; this app reads "
            f"version {VERSION}.")
    steps = doc.get("steps")
    if not isinstance(steps, list) or not steps:
        raise MacroError("The macro has no steps.")
    out = []
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("params", {}), dict):
            raise MacroError(f"Step {i} is malformed.")
        op = step.get("op")
        if op not in OPS:
            raise MacroError(f"Step {i} uses an unknown action {op!r}.")
        params = dict(step.get("params") or {})
        entry = {"op": op, "params": params}
        ask = step.get("ask")
        if ask is not None:
            fields = {f for f, _ in promptable(op, params)}
            if not isinstance(ask, list) or not all(
                    isinstance(f, str) and f in fields for f in ask):
                raise MacroError(
                    f"Step {i} asks for values it doesn't have: {ask!r}.")
            if ask:
                entry["ask"] = list(dict.fromkeys(ask))
        out.append(entry)
    return str(doc.get("name") or macro_name(path)), out


# -- recording ----------------------------------------------------------
class Recorder(QObject):
    """Captures the actions committed between ``start()`` and ``stop()``.

    It mirrors the undo stack for the span of the recording: every committed
    action pushes a mark (its step, or None for an action a macro can't
    replay); an undo takes the newest undoable mark out, a redo puts it back
    where it was. So an undone action leaves the macro, and undo/redo never
    appear as steps. Outputs (plots, exports) are marks undo skips over.

    A plot's step can be linked to the plot (``link_output``) so that changing
    one of its options while recording updates the step (``update_output``):
    the macro keeps the plot as it ended up."""

    changed = pyqtSignal()  # recording started / stopped / step count changed

    def __init__(self, actions, parent=None) -> None:
        super().__init__(parent)
        self.active = False
        # live actions since start, in order: (step or None, undoable?)
        self._marks: list[tuple[dict | None, bool]] = []
        # marks taken off by undo: (position they were at, step)
        self._undone: list[tuple[int, dict | None]] = []
        self._pre_undone = 0                    # undos reaching before start
        self._outputs: dict[int, tuple[object, dict]] = {}  # id(plot) -> step
        actions.performed.connect(self._on_performed)
        actions.noted.connect(self._on_noted)
        actions.undone.connect(self._on_undone)
        actions.redone.connect(self._on_redone)

    def start(self) -> None:
        self.active = True
        self._marks, self._undone, self._pre_undone = [], [], 0
        self._outputs = {}
        self.changed.emit()

    def stop(self) -> list[dict]:
        """End the recording and return its steps."""
        steps = self.steps()
        self.cancel()
        return steps

    def cancel(self) -> None:
        if self.active:
            self.active = False
            self._marks, self._undone, self._pre_undone = [], [], 0
            self._outputs = {}
            self.changed.emit()

    # -- outputs that change after they're made (a plot's options) ---------
    def link_output(self, token) -> None:
        """Link the output just recorded (the newest step) to ``token``, the
        plot it made, so later changes to that plot can update it."""
        if self.active and self._marks and self._marks[-1][0] is not None:
            self._outputs[id(token)] = (token, self._marks[-1][0])

    def relink_output(self, old, new) -> None:
        """The plot moved to a new object (popped out, docked back)."""
        entry = self._outputs.pop(id(old), None)
        if entry is not None:
            self._outputs[id(new)] = (new, entry[1])

    def update_output(self, token, op: str, params: dict, renames: dict) -> bool:
        """Replace the linked step's params (a plot whose options changed).
        True when ``token`` had a step in this recording."""
        entry = self._outputs.get(id(token))
        if not self.active or entry is None or entry[1]["op"] != op:
            return False
        entry[1]["params"] = canonical(op, params, renames)
        self.changed.emit()
        return True

    def steps(self) -> list[dict]:
        return [step for step, _undoable in self._marks if step is not None]

    def count(self) -> int:
        return len(self.steps())

    def _on_performed(self, op: str, params: dict, renames_before: dict) -> None:
        if not self.active:
            return
        step = None
        if op in OPS:
            step = {"op": op, "params": canonical(op, params, renames_before)}
        self._marks.append((step, True))
        self._undone, self._pre_undone = [], 0  # a new action clears redo
        self.changed.emit()

    def _on_noted(self, op: str, params: dict, renames: dict) -> None:
        """An output (plot / export) was made: a step undo never removes."""
        if not self.active or op not in OPS:
            return
        self._marks.append(
            ({"op": op, "params": canonical(op, params, renames)}, False))
        self.changed.emit()

    def _on_undone(self) -> None:
        if not self.active:
            return
        last = next((i for i in range(len(self._marks) - 1, -1, -1)
                     if self._marks[i][1]), None)
        if last is not None:
            self._undone.append((last, self._marks.pop(last)[0]))
        else:
            self._pre_undone += 1  # undid something from before Record
        self.changed.emit()

    def _on_redone(self) -> None:
        if not self.active:
            return
        if self._pre_undone:
            self._pre_undone -= 1
        elif self._undone:
            at, step = self._undone.pop()
            self._marks.insert(min(at, len(self._marks)), (step, True))
        self.changed.emit()

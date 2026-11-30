"""The per-part summaries kept on disk (no Qt): a build's ``<cache>/parts``.

A pass over a large build takes minutes; its result is small (a few numbers
per layer, group and column). This keeps it, **per column**, so

- reopening a build, or a plot, reads no rows at all;
- adding a calculated column (or a statistic on a new column) reads only
  that column;
- a pass that was cancelled carries on from the layers it had finished.

Each column's numbers are filed under a **signature**: a hash of everything
they depend on (the grouping, the column, its calculations and the renames
they go through, the filters, the load recipe, and, for a column made with an
aggregate over layers, the layers it spans). Change any of those and the
signature changes, so stale numbers are never read. Within a signature each
layer carries a **stamp** of its DataStore file (size and modification time):
a layer converted again is summarised again on its own.

Files: ``<root>/<signature>/chunk-<n>.num.parquet`` (layer, keys, rows and
the column's numbers), ``chunk-<n>.txt.parquet`` (a text column's value
counts) and ``chunk-<n>.json`` (the layers and their stamps). Chunks are
written as a pass goes; a later chunk's layer replaces an earlier one's.
The folder is kept under a size limit by dropping the least recently used
signatures.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import shutil
import time
from pathlib import Path

import polars as pl

from . import partsummary as ps

VERSION = 1
LIMIT_BYTES = 512 * 1024 * 1024


def signature(**parts) -> str:
    """A short hash of ``parts`` (JSON with sorted keys)."""
    text = json.dumps({"v": VERSION, **parts}, sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:24]


def file_stamp(path) -> str | None:
    """A file's size and modification time, or None when it can't be read."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return f"{st.st_size}-{st.st_mtime_ns}"


def layer_path(store, layer) -> Path | None:
    """A DataStore layer's Parquet file (a stacked build's: its step's)."""
    try:
        if hasattr(store, "step_of"):
            step = store.step_of(layer)
            return Path(step.store._cache_path(step.local(layer)))
        return Path(store._cache_path(layer))
    except Exception:  # noqa: BLE001 - an unknown store
        return None


def layer_stamp(store, layer) -> str | None:
    """A DataStore layer file's stamp (a stacked build's: its step's file)."""
    path = layer_path(store, layer)
    return file_stamp(path) if path is not None else None


_TABLE_HASHES: dict = {}   # id(table) -> (table, its hash): a part table hashed once


def table_hash(table) -> str | None:
    """A hash of a Polars table's contents (its columns, types and rows)."""
    if table is None:
        return None
    key = id(table)
    hit = _TABLE_HASHES.get(key)
    if hit is not None and hit[0] is table:
        return hit[1]
    try:
        rows = int(table.hash_rows(seed=7).sum()) if table.height else 0
        out = signature(columns=[f"{c}:{t}" for c, t in table.schema.items()],
                        height=table.height, rows=rows)
    except Exception:  # noqa: BLE001 - not a table we can hash: never the same
        out = f"unhashable-{time.time_ns()}"
    if len(_TABLE_HASHES) > 8:
        _TABLE_HASHES.clear()
    _TABLE_HASHES[key] = (table, out)
    return out


def parts_fingerprint(store) -> list:
    """What a store's part assignment puts on the rows (a stacked build's:
    each step's): the method, its distance limit and the parts table."""
    stores = [s.store for s in getattr(store, "steps", None) or []] or [store]
    return [[getattr(s, "_parts_method", None), getattr(s, "_parts_max_dist", None),
             table_hash(getattr(s, "_parts_table", None))] for s in stores]


_COUNTER = itertools.count()


def _chunk_number(folder: Path) -> int:
    """A new chunk's number: after every chunk there, and never one another
    job saving into the same folder at the same time could pick too (two
    plots, or a plot and the Parts view, may keep the same column)."""
    taken = [int(p.stem.split("-")[1]) for p in folder.glob("chunk-*.json")
             if p.stem.split("-")[1].isdigit()]
    stamp = time.time_ns() * 1000 + next(_COUNTER) % 1000
    return max(stamp, max(taken, default=0) + 1)


class PartCache:
    """The ``parts`` folder of a build's cache."""

    def __init__(self, root, limit: int = LIMIT_BYTES) -> None:
        self.root = Path(root)
        self.limit = limit

    def _dir(self, sig: str) -> Path:
        return self.root / sig

    def load(self, sig: str, stamps: dict) -> tuple[pl.DataFrame | None, pl.DataFrame | None, set]:
        """The numbers under ``sig`` for the layers whose stamp is still
        ``stamps[layer]``: (num rows, text rows, those layers). Nothing kept:
        (None, None, set())."""
        folder = self._dir(sig)
        if not folder.is_dir():
            return None, None, set()
        chunks = []
        for meta_path in folder.glob("chunk-*.json"):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                n = int(meta_path.stem.split("-")[1])
            except (OSError, ValueError, IndexError):
                continue
            chunks.append((n, meta_path, meta))
        chunks.sort()
        latest: dict[int, int] = {}          # layer -> the chunk holding it
        for n, _p, meta in chunks:
            for key, stamp in (meta.get("layers") or {}).items():
                layer = int(key)
                if stamp is not None and stamps.get(layer) == stamp:
                    latest[layer] = n
                else:
                    latest.pop(layer, None)  # (a newer chunk had it stale)
        if not latest:
            return None, None, set()
        nums, txts = [], []
        for n, meta_path, _meta in chunks:
            mine = [L for L, c in latest.items() if c == n]
            if not mine:
                continue
            for suffix, out in (("num", nums), ("txt", txts)):
                path = meta_path.with_name(f"chunk-{n}.{suffix}.parquet")
                if path.exists():
                    try:
                        # (an open file: Polars reads a path's [3] as a pattern)
                        with open(path, "rb") as fh:
                            frame = pl.read_parquet(fh)
                        out.append(frame.filter(pl.col(ps.LAYER).is_in(mine)))
                    except Exception:  # noqa: BLE001 - a damaged chunk: not used
                        for L in mine:
                            latest.pop(L, None)
        try:
            folder.touch()  # (recently used)
        except OSError:
            pass
        num = pl.concat(nums, how="vertical_relaxed") if nums else None
        txt = pl.concat(txts, how="vertical_relaxed") if txts else None
        return num, txt, set(latest)

    def save(self, sig: str, num: pl.DataFrame | None, txt: pl.DataFrame | None,
             stamps: dict, meta: dict | None = None) -> None:
        """Keep a chunk of ``sig``'s numbers for the layers in ``stamps``
        (layers without a stamp are left out)."""
        good = {int(L): s for L, s in stamps.items() if s is not None}
        if not good:
            return
        folder = self._dir(sig)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            n = _chunk_number(folder)
            keep = list(good)
            for suffix, frame in (("num", num), ("txt", txt)):
                if frame is not None:
                    part = frame.filter(pl.col(ps.LAYER).is_in(keep))
                    tmp = folder / f"chunk-{n}.{suffix}.parquet.part"
                    part.write_parquet(tmp)
                    tmp.replace(folder / f"chunk-{n}.{suffix}.parquet")
            # The json last: a chunk without one is never read.
            (folder / f"chunk-{n}.json").write_text(json.dumps(
                {"layers": {str(L): s for L, s in good.items()}, "saved": time.time(),
                 **(meta or {})}), encoding="utf-8")
        except OSError:
            return
        self.prune()

    def compact(self, sig: str, stamps: dict, most: int = 4) -> None:
        """With more than ``most`` chunks, ``sig``'s numbers for the layers
        still stamped as in ``stamps`` become one chunk (fewer files to read
        next time); the rest is dropped."""
        folder = self._dir(sig)
        old = sorted(folder.glob("chunk-*.json")) if folder.is_dir() else []
        if len(old) <= most:
            return
        num, txt, have = self.load(sig, stamps)
        if not have:
            return
        keep = {L: stamps[L] for L in have}
        self.save(sig, num, txt, keep)
        newest = max((p for p in folder.glob("chunk-*.json")),
                     key=lambda p: int(p.stem.split("-")[1]))
        for meta in old:
            if meta == newest:
                continue
            n = meta.stem.split("-")[1]
            try:
                meta.unlink()  # (the json first: a chunk without one is unread)
                for suffix in ("num", "txt"):
                    (folder / f"chunk-{n}.{suffix}.parquet").unlink(missing_ok=True)
            except OSError:
                pass

    def size(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file()) \
            if self.root.is_dir() else 0

    def prune(self) -> None:
        """Drop the least recently used signatures until under the limit."""
        if not self.root.is_dir():
            return
        try:
            dirs = [(d.stat().st_mtime, d, sum(p.stat().st_size for p in d.iterdir()))
                    for d in self.root.iterdir() if d.is_dir()]
        except OSError:
            return
        total = sum(s for *_x, s in dirs)
        for _t, d, s in sorted(dirs):
            if total <= self.limit:
                break
            shutil.rmtree(d, ignore_errors=True)
            total -= s

    def clear(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


class CacheSpec:
    """What ``spanshape.summarise`` needs to use a ``PartCache``: the cache,
    each layer's stamp, and each column's signature (from ``context``: the
    keys, derivations, filters, renames, load recipe and span, plus the
    plan's knowledge of which columns aggregate across layers)."""

    def __init__(self, cache: PartCache, stamp, context: dict, every: int = 25) -> None:
        self.cache = cache
        self.stamp = stamp
        self.context = context
        self.every = every   # layers between chunks (what a cancel keeps)

    def sig(self, column: str, kind: str, keys, plan) -> str:
        """The signature of ``column`` (``kind`` "num" or "txt") grouped by
        ``keys``."""
        from . import plotneeds

        ctx = self.context
        derivations, filters = ctx.get("derivations") or [], ctx.get("filters") or []
        need = plotneeds.depends_on({column, *keys}, derivations=derivations, filters=filters)
        renames = ctx.get("renames") or {}
        levels = getattr(plan, "col_levels", {}) or {}
        from .derive import FILTERS
        spans = any(levels.get(c, 0) != 0 for c in need) or levels.get(FILTERS, 0) != 0
        return signature(
            keys=list(keys), column=column, kind=kind,
            calcs=[d for d in derivations if d.get("name") in need],
            filters=list(filters),
            renames={o: n for o, n in renames.items() if o in need or n in need},
            recipe=ctx.get("recipe") or {},
            span=list(ctx.get("span") or []) if spans else None)

"""OHPAL's AMPM pipeline: the DataStore, sampling, masking, clustering, parts,
statistics, correction, config, build setup and stacked builds.

The submodules load when first used (``ohpal.ampm.masking``, ``from
ohpal.ampm import DataStore``, ...), not when the package is imported, so a
program that needs one of them doesn't load them all: OHPAL DataHUB Setup
uses ``ohpal.ampm.datahub`` alone, and the pipeline would bring SciPy,
scikit-learn, trimesh and Shapely into its build and its start-up.
"""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

_SUBMODULES = frozenset({
    "cluster_cache", "clustering", "config", "correction", "mask_cache",
    "masking", "parts", "sampling", "setup_build", "stacked", "stats",
})
# Names from submodules, given here as they always were.
_NAMES = {
    "DataStore": "datastore",
    "load_config": "config",
    "create_or_load_config": "config",
}

__all__ = [
    "DataStore",
    "load_config",
    "create_or_load_config",
    "sampling",
    "masking",
    "mask_cache",
    "clustering",
    "cluster_cache",
    "parts",
    "stats",
    "correction",
    "config",
    "setup_build",
    "stacked",
]


def __getattr__(name: str):
    """Load a submodule, or a name from one, the first time it's asked for."""
    if name in _SUBMODULES:
        return importlib.import_module(f"{__name__}.{name}")
    if name in _NAMES:
        value = getattr(importlib.import_module(f"{__name__}.{_NAMES[name]}"), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


if TYPE_CHECKING:  # for type checkers and editors: the names as before
    from . import (
        cluster_cache,
        clustering,
        config,
        correction,
        mask_cache,
        masking,
        parts,
        sampling,
        setup_build,
        stacked,
        stats,
    )
    from .config import create_or_load_config, load_config
    from .datastore import DataStore

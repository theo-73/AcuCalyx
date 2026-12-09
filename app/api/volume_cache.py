"""
AcuCalyx API: Thread-Safe LRU Volume Cache & Shared CT Volume Loader

Centralizes bounded in-memory CT volume caching and DICOM/NIfTI disk loading
across main.py, routes_drr.py, and routes_ultrasound.py without circular imports.
"""

from collections import OrderedDict
import logging
import threading
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException
import numpy as np

from app.api.case_store import get_case_dir, resolve_case_input_path

logger = logging.getLogger("acucalyx.api.volume_cache")

MAX_CACHED_VOLUMES = 3
MAX_CACHED_VOLUME_BYTES = 1024 * 1024 * 1024  # 1 GB memory ceiling
_ACTIVE_VOLUMES: OrderedDict[str, Dict[str, Any]] = OrderedDict()
_ACTIVE_VOLUMES_LOCK = threading.Lock()


def _get_active_volumes_bytes() -> int:
    total = 0
    for item in _ACTIVE_VOLUMES.values():
        v = item.get("volume")
        if hasattr(v, "nbytes"):
            total += v.nbytes
    return total


def get_cached_volume(case_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves volume from cache and updates LRU recency position."""
    with _ACTIVE_VOLUMES_LOCK:
        if case_id in _ACTIVE_VOLUMES:
            _ACTIVE_VOLUMES.move_to_end(case_id)
            return _ACTIVE_VOLUMES[case_id]
        return None


def set_cached_volume(case_id: str, vol: np.ndarray, spatial: Any) -> None:
    """Stores volume in LRU cache, evicting least recently accessed case if count or byte ceiling exceeded."""
    with _ACTIVE_VOLUMES_LOCK:
        if case_id in _ACTIVE_VOLUMES:
            _ACTIVE_VOLUMES.move_to_end(case_id)
        else:
            incoming_bytes = getattr(vol, "nbytes", 0)
            while _ACTIVE_VOLUMES and (
                len(_ACTIVE_VOLUMES) >= MAX_CACHED_VOLUMES
                or (_get_active_volumes_bytes() + incoming_bytes > MAX_CACHED_VOLUME_BYTES)
            ):
                evicted_id, _ = _ACTIVE_VOLUMES.popitem(last=False)
                logger.info(f"LRU Cache Eviction: Cleared volume memory for case {evicted_id}")
        _ACTIVE_VOLUMES[case_id] = {"volume": vol, "spatial": spatial}


def evict_cached_volume(case_id: str) -> None:
    """Removes a case's volume from the in-memory LRU cache if present."""
    with _ACTIVE_VOLUMES_LOCK:
        _ACTIVE_VOLUMES.pop(case_id, None)


def clear_cached_volumes() -> None:
    """Clears all cached volumes from memory."""
    with _ACTIVE_VOLUMES_LOCK:
        _ACTIVE_VOLUMES.clear()


def load_or_get_case_volume(
    case_id: str,
    meta: Optional[Dict[str, Any]] = None,
    *,
    default_filename: Optional[str] = None,
    raise_on_missing: bool = True,
) -> Optional[Tuple[np.ndarray, Any]]:
    """
    Returns (volume_hu, spatial_orientation) from the LRU cache or loads it from DICOM/NIfTI on disk.
    On cache miss, populates the cache cleanly; raises HTTP 404 when imaging is absent and raise_on_missing=True.
    """
    cached = get_cached_volume(case_id)
    if cached is not None and "volume" in cached and "spatial" in cached:
        return cached["volume"], cached["spatial"]

    if meta is not None:
        input_path = resolve_case_input_path(case_id, meta)
    elif default_filename:
        input_path = get_case_dir(case_id) / "raw" / default_filename
    else:
        input_path = resolve_case_input_path(case_id)

    if not input_path.exists():
        if raise_on_missing:
            raise HTTPException(
                status_code=404,
                detail=f"Source imaging path not found for case '{case_id}'.",
            )
        return None

    if input_path.is_dir():
        from acucalyx.ingestion.dicom import load_dicom_series
        res = load_dicom_series(input_path)
    else:
        from acucalyx.ingestion.nifti import load_research_nifti
        res = load_research_nifti(input_path)

    vol, spatial = res.volume_hu, res.spatial_orientation
    set_cached_volume(case_id, vol, spatial)
    return vol, spatial

"""Save, record and load trained models.

Layout:  models/<name>/<version>.joblib  and  models/<name>/latest.json
Every training also writes one ML_Model_Run row (MySQL) and one ml_run_logs
document (MongoDB). Loading is lazy and cached in memory. If a file is missing
``load`` returns None and the callers use their fallback - the app never
crashes because a model is missing.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib

from app.config import settings
from app.db import mongo, mysql

log = logging.getLogger(__name__)


class NotEnoughData(ValueError):
    """The data needed to train a model does not exist (the app then uses the model's fallback)."""
_models_dir: Path = settings.models_path
_cache: dict[str, tuple[str, Any]] = {}  # name -> (version, object)
_lock = threading.Lock()


def set_models_dir(path: Path) -> None:
    """Use another folder (the tests use a temporary one)."""
    global _models_dir
    _models_dir = Path(path)
    clear_cache()


def models_dir() -> Path:
    return _models_dir


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def remove_all() -> list[str]:
    """Delete every saved model (used when the data is replaced: old models describe old data)."""
    import shutil

    removed = []
    for name in ("forecast", "conversion", "rating"):
        folder = _models_dir / name
        if folder.exists():
            shutil.rmtree(folder)
            removed.append(name)
    clear_cache()
    return removed


def save(name: str, obj: Any, metrics: dict[str, Any], rows_used: int, params: dict[str, Any] | None = None,
         started_at: datetime | None = None, notes: str = "") -> dict[str, Any]:
    """Store a trained model and record the run. Returns the latest.json content."""
    now = datetime.now(timezone.utc)
    version = now.strftime("%Y%m%d-%H%M%S-%f")
    folder = _models_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{version}.joblib"
    joblib.dump(obj, path)
    run_id = record_run(name, version, metrics, str(path), rows_used)
    info = {"name": name, "version": version, "path": str(path), "trained_at": now.isoformat(),
            "metrics": metrics, "rows_used": rows_used, "run_id": run_id}
    (folder / "latest.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
    mongo.safe_insert("ml_run_logs", {"model": name, "started_at": started_at or now, "finished_at": now,
                                      "params": params or {}, "metrics": metrics, "notes": notes, "run_id": run_id})
    with _lock:
        _cache[name] = (version, obj)
    return info


def record_run(name: str, version: str, metrics: dict[str, Any], artifact: str | None, rows_used: int) -> int:
    return mysql.execute(
        "INSERT INTO ML_Model_Run (Model_Name, Version, Trained_At, Metrics, Artifact_Path, Rows_Used) "
        "VALUES (:n, :v, UTC_TIMESTAMP(), :m, :p, :r)",
        {"n": name, "v": version, "m": json.dumps(metrics, default=str), "p": artifact, "r": rows_used})


def latest_info(name: str) -> dict[str, Any] | None:
    f = _models_dir / name / "latest.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(name: str) -> Any | None:
    """The latest model object, or None if there is none (callers then use a fallback)."""
    info = latest_info(name)
    if info is None:
        return None
    with _lock:
        cached = _cache.get(name)
        if cached and cached[0] == info["version"]:
            return cached[1]
    path = Path(info["path"])
    if not path.exists():
        path = _models_dir / name / f"{info['version']}.joblib"  # folder may have been moved
        if not path.exists():
            return None
    try:
        obj = joblib.load(path)
    except Exception as exc:  # a corrupt file must not take the API down
        log.warning("Could not load model %s: %s", name, exc)
        return None
    with _lock:
        _cache[name] = (info["version"], obj)
    return obj


def age_days(name: str) -> float | None:
    info = latest_info(name)
    if info is None:
        return None
    trained = datetime.fromisoformat(info["trained_at"])
    return (datetime.now(timezone.utc) - trained).total_seconds() / 86400


def status() -> dict[str, Any]:
    out = {}
    for name in ("forecast", "conversion", "rating"):
        info = latest_info(name)
        out[name] = {"available": load(name) is not None,
                     "version": info["version"] if info else None,
                     "trained_at": info["trained_at"] if info else None}
    return out

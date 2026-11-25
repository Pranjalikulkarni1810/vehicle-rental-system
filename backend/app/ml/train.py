"""Train the models and print a metrics table.

    python -m app.ml.train --all            (or --forecast / --conversion / --rating)

The relocation optimizer (model 2) has nothing to train; it is solved fresh
each time a plan is generated (see app/ml/relocation.py).
All metrics come from the team dataset, which is SYNTHETIC (randomly generated).
"""
from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from typing import Any

from app.ml import conversion, forecast, rating_models, registry

TRAINERS: dict[str, Callable[[], dict[str, Any]]] = {
    "forecast": forecast.train,
    "conversion": conversion.train,
    "rating": rating_models.train,
}


def train_all(names: list[str] | None = None) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name in names or list(TRAINERS):
        t0 = time.perf_counter()
        try:
            results[name] = {"ok": True, "metrics": TRAINERS[name](), "seconds": round(time.perf_counter() - t0, 1)}
        except registry.NotEnoughData as exc:  # no data for this model: not an error, the fallback is used
            results[name] = {"ok": True, "skipped": str(exc), "metrics": {}, "seconds": round(time.perf_counter() - t0, 1)}
        except Exception as exc:  # one failing model must not stop the others
            results[name] = {"ok": False, "error": str(exc), "seconds": round(time.perf_counter() - t0, 1)}
    return results


def metrics_table(results: dict[str, Any]) -> str:
    lines = ["Model            | Metric                         | Value    | Baseline", "-" * 70]

    def row(model: str, metric: str, value: Any, base: Any = "") -> None:
        lines.append(f"{model:16s} | {metric:30s} | {value!s:8s} | {base!s}")

    for name, res in results.items():
        if not res["ok"]:
            row(name, "FAILED", "-", res["error"][:60])
            continue
        if res.get("skipped"):
            row(name, "SKIPPED (fallback in use)", "-", res["skipped"][:70])
            continue
        m = res["metrics"]
        if name == "forecast":
            for cls in forecast.CLASSES:
                if cls in m:
                    c = m[cls]
                    row(name, f"{cls} MAE (8-week test)", c["mae"], c["baseline_mae"])
                    row(name, f"{cls} WAPE", c["wape"], c["baseline_wape"])
                    row(name, f"{cls} uses baseline?", c["use_baseline"])
        elif name == "conversion":
            row(name, "ROC-AUC (time split)", m["roc_auc"])
            row(name, "log-loss", m["log_loss"])
        elif name == "rating":
            for key in ("car", "driver", "value"):
                if key in m:
                    row(name, f"{key}_score MAE", m[key]["mae"], m[key]["baseline_global_mean_mae"])
        row(name, "training seconds", res["seconds"])
    lines.append("NOTE: the team dataset is SYNTHETIC (randomly generated), so these metrics are not real-world accuracy.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train the ML models")
    ap.add_argument("--all", action="store_true")
    for name in TRAINERS:
        ap.add_argument(f"--{name}", action="store_true")
    args = ap.parse_args()
    chosen = [n for n in TRAINERS if getattr(args, n)] or list(TRAINERS)
    results = train_all(None if args.all else chosen)
    print(metrics_table(results))
    if not all(r["ok"] for r in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

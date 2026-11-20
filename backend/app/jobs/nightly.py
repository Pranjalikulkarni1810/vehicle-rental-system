"""The nightly job (Section 8.13). Also callable from the admin UI.

    python -m app.jobs.nightly [--force]

Steps, in order; a failure in one step is logged and the others still run:
  1 rating rules for all vehicles and drivers
  2 retrain the models if the newest is older than 7 days (or --force)
  3 forecast the next 7 days
  4 recompute Price_Factor (branch x class x next 7 days) with the utilization rule
  5 generate relocation plans
  6 expire stale plans
  7 write a summary to ml_run_logs
"""
from __future__ import annotations

import argparse
import json
import logging
import time
import traceback
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import mongo, mysql
from app.ml import forecast, registry, relocation
from app.ml.data import today_local
from app.services import policy, rating_rules

log = logging.getLogger(__name__)
RETRAIN_AFTER_DAYS = 7


def utilization_multiplier(u: float) -> float:
    """Rule of Section 8.3 step 9: U = predicted x safety / free stock."""
    if u < 0.5:
        return 0.90
    if u < 0.8:
        return 1.00
    if u < 1.0:
        return 1.15
    if u <= 1.3:
        return 1.30
    return 1.40


def recompute_price_factors(days: int = 7) -> int:
    safety = policy.num("DEMAND_SAFETY_FACTOR")
    stock = {(int(r["Branch_ID"]), r["Vehicle_Class"]): int(r["Total"])
             for r in mysql.fetch_all("SELECT Branch_ID, Vehicle_Class, Total FROM v_branch_stock")}
    rows = []
    start = today_local()
    for d in range(days):
        day = start + timedelta(days=d)
        for cls in ("TwoWheeler", "FourWheeler"):
            units = relocation.vehicle_units(cls, day)
            free: dict[int, int] = {}
            for unit in units:
                if unit["Status"] == "Available" and unit["free_day"]:
                    free[int(unit["branch"])] = free.get(int(unit["branch"]), 0) + 1
            fc = relocation.forecasts_for(day)
            for (b, c), _ in stock.items():
                if c != cls:
                    continue
                predicted = fc.get((b, cls), 0.0)
                u = predicted * safety / max(1, free.get(b, 0))
                rows.append({"b": b, "c": cls, "d": day, "u": round(min(u, 99.0), 3),
                             "m": utilization_multiplier(u)})
    if rows:
        from sqlalchemy import text

        with mysql.connect() as conn:
            conn.execute(text("REPLACE INTO Price_Factor (Branch_ID, Vehicle_Class, Valid_Date, Utilization_Forecast, "
                              "Demand_Multiplier, Generated_At) VALUES (:b, :c, :d, :u, :m, UTC_TIMESTAMP())"), rows)
    return len(rows)


def retrain_if_needed(force: bool) -> dict[str, Any]:
    from app.ml.train import train_all

    ages = {name: registry.age_days(name) for name in ("forecast", "conversion", "rating")}
    stale = [n for n, a in ages.items() if force or a is None or a > RETRAIN_AFTER_DAYS]
    if not stale:
        return {"retrained": [], "ages_days": {k: round(v, 2) for k, v in ages.items() if v is not None}}
    results = train_all(stale)
    return {"retrained": stale, "ok": {k: v["ok"] for k, v in results.items()},
            "errors": {k: v.get("error") for k, v in results.items() if not v["ok"]}}


def run(force: bool = False, actor_id: int | None = None) -> dict[str, Any]:
    steps: list[tuple[str, Callable[[], Any]]] = [
        ("1_rating_rules", lambda: {"actions": rating_rules.run_all()}),
        ("2_retrain", lambda: retrain_if_needed(force)),
        ("3_forecast", lambda: {"rows": len(forecast.forecast_next(7))}),
        ("4_price_factors", lambda: {"rows": recompute_price_factors(7)}),
        ("5_relocation", lambda: _reloc_summary(relocation.generate_plans(actor_id=actor_id))),
        ("6_expire_stale_plans", lambda: {"expired": relocation.expire_stale()}),
    ]
    started = datetime.now(timezone.utc)
    summary: dict[str, Any] = {"started_at": started.isoformat(), "steps": {}}
    for name, fn in steps:
        t0 = time.perf_counter()
        try:
            summary["steps"][name] = {"ok": True, "result": fn(), "seconds": round(time.perf_counter() - t0, 2)}
        except Exception as exc:  # keep going with the next step
            log.exception("nightly step %s failed", name)
            summary["steps"][name] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}",
                                      "trace": traceback.format_exc(limit=3),
                                      "seconds": round(time.perf_counter() - t0, 2)}
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    doc_id = mongo.safe_insert("ml_run_logs", {"model": "nightly", "started_at": started,
                                                "finished_at": datetime.now(timezone.utc),
                                                "params": {"force": force}, "metrics": summary, "notes": ""})
    summary["steps"]["7_summary_logged"] = {"ok": doc_id is not None,
                                            "result": {"ml_run_logs_id": doc_id} if doc_id else
                                            {"note": "MongoDB unavailable; summary not stored"}}
    return summary


def _reloc_summary(s: dict[str, Any]) -> dict[str, Any]:
    return {k: s[k] for k in ("plans", "unmet_before", "unmet_after", "total_cost", "estimated_value", "methods")}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser(description="Run the nightly job now")
    ap.add_argument("--force", action="store_true", help="retrain models even if they are recent")
    args = ap.parse_args()
    summary = run(force=args.force)
    for name, step in summary["steps"].items():
        status = "OK  " if step["ok"] else "FAIL"
        detail = step.get("result") if step["ok"] else step.get("error")
        print(f"[{status}] {name}: {json.dumps(detail, default=str)[:300]}")
    if not all(s["ok"] for s in summary["steps"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

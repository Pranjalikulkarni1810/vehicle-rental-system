"""FastAPI application: routers, CORS, one error format, health check, scheduler.

Run:  uvicorn app.main:app --port 8000      (docs at http://localhost:8000/docs)
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import scheduler
from app.config import settings
from app.db import mongo, mysql
from app.db.mysql import DbRuleError
from app.errors import ApiError, from_db_code
from app.ml import registry
from app.routers import (
    admin_bookings,
    admin_fleet,
    admin_ml,
    admin_relocation,
    auth,
    customers,
    novelty,
    reports,
    search,
)

logging.basicConfig(level=settings.log_level)
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    mongo.ensure_collections()  # creates collections and indexes; fine if Mongo is down
    if settings.scheduler_enabled:
        scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Intelligent Vehicle Rental System", version="1.0.0", lifespan=lifespan,
              description="Bengaluru vehicle rental platform: MySQL + MongoDB, dynamic pricing, "
                          "demand forecast, relocation optimizer and rating rules. "
                          "All ML models are trained on SYNTHETIC data.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

for r in (auth, search, customers, admin_bookings, admin_fleet, admin_relocation, admin_ml, reports, novelty):
    app.include_router(r.router)


# ------------------------------------------------------------------ one error shape everywhere
@app.exception_handler(ApiError)
async def api_error(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.body())


@app.exception_handler(DbRuleError)
async def db_rule_error(_: Request, exc: DbRuleError) -> JSONResponse:
    err = from_db_code(exc.code)
    return JSONResponse(status_code=err.status, content=err.body())


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [{"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]),
               "message": str(e["msg"]).removeprefix("Value error, ")} for e in exc.errors()]
    msg = "; ".join(f"{f['field']}: {f['message']}" for f in fields[:3])
    return JSONResponse(status_code=422, content={"error": {"code": "VALIDATION_ERROR", "message": msg,
                                                            "fields": fields}})


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": code, "message": str(exc.detail)}})


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error", exc_info=exc)
    return JSONResponse(status_code=500, content={"error": {"code": "INTERNAL_ERROR",
                                                            "message": "Something went wrong on our side."}})


@app.get("/api/health", tags=["health"])
def health() -> dict[str, Any]:
    try:
        mysql_ok = mysql.scalar("SELECT 1") == 1
    except Exception:
        mysql_ok = False
    models = registry.status()
    return {"status": "ok" if mysql_ok else "degraded", "mysql": mysql_ok, "mongo": mongo.is_up(),
            "models": models, "scheduler": scheduler.is_running(), "synthetic_data": True}

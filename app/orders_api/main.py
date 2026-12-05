"""
A small orders API whose only job is to produce realistic metrics.

Failure can be injected at runtime (POST /admin/chaos) to watch alerts fire and resolve.
"""

from __future__ import annotations

import asyncio
import os
import random
import time
from collections.abc import Awaitable, Callable
from itertools import count

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.routing import APIRoute
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import __version__
from .metrics import APP_INFO, CHAOS_ERROR_RATE, CHAOS_LATENCY, IN_PROGRESS, LATENCY, ORDERS, REQUESTS

app = FastAPI(title="orders-api", version=__version__)
APP_INFO.info({"version": __version__})

ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "dev-admin-token")
chaos = {
    "error_rate": float(os.environ.get("CHAOS_ERROR_RATE", "0")),
    "latency": float(os.environ.get("CHAOS_LATENCY_MS", "0")) / 1000,
}
CHAOS_ERROR_RATE.set(chaos["error_rate"])
CHAOS_LATENCY.set(chaos["latency"])

MAX_ORDERS = 10_000  # the load generator runs for hours; keep memory bounded
ids = count(1)
orders: dict[int, dict[str, object]] = {}


def route_template(request: Request) -> str:
    """The matched route ("/api/orders/{order_id}") rather than the raw path, or "other" for unknown URLs."""
    route = request.scope.get("route")
    return route.path if isinstance(route, APIRoute) else "other"


@app.middleware("http")
async def observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.url.path == "/metrics":
        return await call_next(request)
    IN_PROGRESS.inc()
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # Recorded in `finally` so failures and injected errors are measured too.
        IN_PROGRESS.dec()
        route = route_template(request)
        REQUESTS.labels(request.method, route, str(status)).inc()
        LATENCY.labels(request.method, route).observe(time.perf_counter() - start)


class OrderIn(BaseModel):
    item: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=100)
    channel: str = Field(default="web", pattern="^(web|mobile|api)$")


class ChaosIn(BaseModel):
    error_rate: float = Field(ge=0, le=1)
    latency_ms: int = Field(ge=0, le=10_000)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


async def inject_chaos() -> None:
    """Applied to the API routes only, after routing, so injected failures carry the real route label."""
    if chaos["latency"]:
        await asyncio.sleep(chaos["latency"] * random.uniform(0.5, 1.5))
    if random.random() < chaos["error_rate"]:
        raise HTTPException(503, "injected failure")


api = APIRouter(prefix="/api", dependencies=[Depends(inject_chaos)])


@api.get("/orders")
async def list_orders(limit: int = 20) -> list[dict[str, object]]:
    await asyncio.sleep(random.uniform(0.005, 0.03))  # simulated database time
    return list(orders.values())[-limit:]


@api.post("/orders", status_code=201)
async def create_order(body: OrderIn) -> dict[str, object]:
    await asyncio.sleep(random.uniform(0.02, 0.08))
    order_id = next(ids)
    orders[order_id] = {"id": order_id, **body.model_dump()}
    if len(orders) > MAX_ORDERS:
        del orders[next(iter(orders))]
    ORDERS.labels(body.channel).inc()
    return orders[order_id]


@api.get("/orders/{order_id}")
async def get_order(order_id: int) -> dict[str, object]:
    await asyncio.sleep(random.uniform(0.002, 0.015))
    if order_id not in orders:
        raise HTTPException(404, "order not found")
    return orders[order_id]


app.include_router(api)


@app.post("/admin/chaos")
async def set_chaos(body: ChaosIn, x_admin_token: str = Header(default="")) -> dict[str, float]:
    if x_admin_token != ADMIN_TOKEN:
        raise HTTPException(403, "invalid admin token")
    chaos["error_rate"] = body.error_rate
    chaos["latency"] = body.latency_ms / 1000
    CHAOS_ERROR_RATE.set(body.error_rate)
    CHAOS_LATENCY.set(chaos["latency"])
    return chaos

"""
Steady, slightly bursty traffic against orders-api so dashboards and alerts have data.

Standard library only: it runs in the same image as the API (`python -m orders_api.loadgen`).
"""

from __future__ import annotations

import json
import math
import os
import random
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

TARGET = os.environ.get("TARGET", "http://localhost:8000").rstrip("/")
RPS = float(os.environ.get("RPS", "8"))
ITEMS = ["keyboard", "monitor", "mouse", "headset", "webcam", "laptop stand"]


def call(method: str, path: str, body: dict[str, object] | None = None) -> int:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(TARGET + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0  # connection refused while the API restarts; Prometheus sees it as a down target


def one_request(posted: float) -> int:
    """`posted` is roughly how many orders exist, so lookups mostly hit and sometimes 404."""
    roll = random.random()
    if roll < 0.35:
        return call(
            "POST",
            "/api/orders",
            {
                "item": random.choice(ITEMS),
                "quantity": random.randint(1, 5),
                "channel": random.choices(["web", "mobile", "api"], [6, 3, 1])[0],
            },
        )
    if roll < 0.75 or not posted:
        return call("GET", "/api/orders?limit=10")
    if roll < 0.97:
        return call("GET", f"/api/orders/{random.randint(1, int(posted * 1.1) + 1)}")  # some 404s, on purpose
    return call("GET", "/api/does-not-exist")


def current_rps(t: float) -> float:
    """A slow 10-minute wave (±40%) so graphs look like real traffic, not a flat line."""
    return max(0.5, RPS * (1 + 0.4 * math.sin(2 * math.pi * t / 600)))


def main() -> None:
    print(f"loadgen → {TARGET} at ~{RPS} req/s", flush=True)
    posted = 0.0
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=32) as pool:
        while True:
            pool.submit(one_request, posted)
            posted += 0.35
            time.sleep(random.expovariate(current_rps(time.monotonic() - start)))  # Poisson arrivals


if __name__ == "__main__":
    main()

import re

import pytest
from fastapi.testclient import TestClient

from orders_api.main import app, chaos

client = TestClient(app)


def metric(name: str, **labels: str) -> float:
    """Reads one sample from /metrics."""
    text = client.get("/metrics").text
    sel = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        m = re.match(r"^(\w+)(?:\{(.*)\})? (\S+)$", line)
        if not m or m.group(1) != name:
            continue
        got = ",".join(sorted((m.group(2) or "").split(","))) if m.group(2) else ""
        if got == sel:
            return float(m.group(3))
    return 0.0


@pytest.fixture(autouse=True)
def no_chaos():
    chaos.update(error_rate=0.0, latency=0.0)
    yield
    chaos.update(error_rate=0.0, latency=0.0)


def test_orders_flow_and_red_metrics():
    before = metric("http_requests_total", method="POST", route="/api/orders", status="201")
    r = client.post("/api/orders", json={"item": "kalem", "quantity": 2, "channel": "mobile"})
    assert r.status_code == 201
    oid = r.json()["id"]
    assert client.get(f"/api/orders/{oid}").json()["item"] == "kalem"
    assert metric("http_requests_total", method="POST", route="/api/orders", status="201") == before + 1
    assert metric("orders_created_total", channel="mobile") >= 1
    assert metric("http_request_duration_seconds_count", method="GET", route="/api/orders/{order_id}") >= 1


def test_route_templates_keep_cardinality_bounded():
    for i in range(5):
        client.get(f"/api/orders/{1000 + i}")
        client.get(f"/no/such/path/{i}")
    text = client.get("/metrics").text
    assert 'route="/api/orders/{order_id}",status="404"' in text
    assert 'route="other",status="404"' in text
    assert "/api/orders/1000" not in text and "/no/such/path" not in text


def test_validation_errors_are_counted_as_4xx():
    r = client.post("/api/orders", json={"item": "", "quantity": 0})
    assert r.status_code == 422
    assert metric("http_requests_total", method="POST", route="/api/orders", status="422") >= 1


def test_chaos_requires_token_and_injects_errors():
    assert client.post("/admin/chaos", json={"error_rate": 1, "latency_ms": 0}).status_code == 403
    r = client.post(
        "/admin/chaos", json={"error_rate": 1, "latency_ms": 0}, headers={"X-Admin-Token": "dev-admin-token"}
    )
    assert r.status_code == 200
    assert metric("chaos_error_rate") == 1
    assert client.get("/api/orders").status_code == 503
    assert client.get("/health").status_code == 200  # only /api is affected
    assert metric("http_requests_total", method="GET", route="/api/orders", status="503") >= 1


def test_loadgen_mix_hits_known_routes(monkeypatch):
    from orders_api import loadgen

    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(loadgen, "call", lambda method, path, body=None: seen.append((method, path)) or 200)
    for _ in range(400):
        loadgen.one_request(3)
    methods = {m for m, _ in seen}
    assert methods == {"GET", "POST"}
    assert any(p.startswith("/api/orders/") for _, p in seen)
    assert 0.5 <= loadgen.current_rps(0) / loadgen.RPS <= 1.5


def test_alert_sink_formats_alertmanager_payload():
    from orders_api.alert_sink import format_alerts

    payload = {
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {"alertname": "ErrorBudgetBurnFast", "severity": "critical", "job": "orders-api"},
                "annotations": {"summary": "orders-api is burning its error budget 14x faster than allowed"},
            },
            {"status": "resolved", "labels": {"alertname": "TargetDown", "severity": "critical"}, "annotations": {}},
        ],
    }
    lines = format_alerts(payload, "critical")
    assert lines[0] == (
        "[critical] FIRING   ErrorBudgetBurnFast (critical): "
        "orders-api is burning its error budget 14x faster than allowed"
    )
    assert lines[1].startswith("[critical] RESOLVED TargetDown")

#!/usr/bin/env bash
# End-to-end check of a running stack: scrape -> recording rules -> dashboards -> alert -> Alertmanager -> webhook.
# Usage: docker compose up -d --build --wait && bash scripts/smoke.sh
set -euo pipefail

PROM=${PROM:-http://localhost:9090}
GRAFANA=${GRAFANA:-http://localhost:3000}
API=${API:-http://localhost:8000}
TOKEN=${ADMIN_TOKEN:-dev-admin-token}

step() { printf '\n==> %s\n' "$*"; }
retry() { # retry <seconds> <description> <command...>
  local deadline=$((SECONDS + $1)) what=$2; shift 2
  until "$@" >/dev/null 2>&1; do
    if ((SECONDS > deadline)); then echo "FAILED: $what"; exit 1; fi
    sleep 5
  done
  echo "ok: $what"
}
query() { curl -fsS "$PROM/api/v1/query" --data-urlencode "query=$1" | jq -e "$2"; }

step "Prometheus scrapes every target"
retry 120 "all targets up" query 'count(up == 1)' '.data.result[0].value[1] == "5"'

step "Recording rules produce data"
retry 120 "request rate recorded" query 'sum(job_route_status:http_requests:rate5m{job="orders-api"})' '.data.result[0].value[1] | tonumber > 0'
retry 60 "error ratio recorded (0 while healthy)" query 'job:slo_errors_per_request:ratio_rate5m' '.data.result[0].value[1] == "0"'

step "Grafana has the provisioned dashboards and a working datasource"
retry 60 "dashboards provisioned" bash -c "curl -fsS -u admin:\${GRAFANA_ADMIN_PASSWORD:-admin} '$GRAFANA/api/search?type=dash-db' | jq -e 'map(.uid) | contains([\"orders-api\", \"host\"])'"
curl -fsS -u "admin:${GRAFANA_ADMIN_PASSWORD:-admin}" "$GRAFANA/api/datasources/uid/prometheus/health" | jq -e '.status == "OK"' >/dev/null && echo "ok: datasource healthy"

step "Inject failures and wait for the fast-burn page to reach the webhook"
curl -fsS -X POST "$API/admin/chaos" -H "X-Admin-Token: $TOKEN" -H 'Content-Type: application/json' \
  -d '{"error_rate": 0.5, "latency_ms": 0}' >/dev/null
trap 'curl -fsS -X POST "$API/admin/chaos" -H "X-Admin-Token: $TOKEN" -H "Content-Type: application/json" -d "{\"error_rate\": 0, \"latency_ms\": 0}" >/dev/null || true' EXIT
retry 300 "ErrorBudgetBurnFast firing" query 'ALERTS{alertname="ErrorBudgetBurnFast", alertstate="firing"}' '.data.result | length == 1'
retry 90 "alert delivered to alert-sink" bash -c "docker compose logs alert-sink | grep -q 'FIRING   ErrorBudgetBurnFast'"

echo; echo "Smoke test passed."

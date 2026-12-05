# Observability Stack

[![CI](https://github.com/yusuftopal-eng/observability-stack/actions/workflows/ci.yml/badge.svg)](https://github.com/yusuftopal-eng/observability-stack/actions/workflows/ci.yml)
![Prometheus 3.5](https://img.shields.io/badge/Prometheus-3.5-E6522C)
![Grafana 11.6](https://img.shields.io/badge/Grafana-11.6-F46800)
![License](https://img.shields.io/badge/license-MIT-green)

A complete, reproducible monitoring setup you can start with one command: **Prometheus, Alertmanager, Grafana and
node-exporter** watching an instrumented demo service, with **SLO-based alerting**, provisioned dashboards, a runbook,
and **unit tests for the alert rules**. Break the service on purpose and watch the page arrive.

```console
$ docker compose up -d --build --wait
$ make chaos-on        # 30% of requests start failing
$ docker compose logs -f alert-sink
alert-sink-1  | [critical] FIRING   ErrorBudgetBurnFast (critical): orders-api is burning its error budget 14x faster than allowed
$ make chaos-off
alert-sink-1  | [critical] RESOLVED ErrorBudgetBurnFast (critical): orders-api is burning its error budget 14x faster than allowed
```

## Architecture

```mermaid
flowchart LR
  loadgen[loadgen<br/>Poisson traffic] -->|HTTP| api[orders-api<br/>FastAPI + /metrics]
  prom[(Prometheus<br/>recording + alert rules)] -->|scrape 15s| api
  prom -->|scrape| node[node-exporter]
  prom -->|scrape| am
  prom -->|firing alerts| am[Alertmanager<br/>grouping, routing, inhibition]
  am -->|webhook| sink[alert-sink<br/>prints notifications]
  graf[Grafana<br/>provisioned dashboards] -->|PromQL| prom
  graf -->|alerts view| am
```

| Service | URL | Purpose |
|---|---|---|
| Grafana | http://localhost:3000 | Dashboards (anonymous read-only; admin password in `.env`) |
| Prometheus | http://localhost:9090 | Metrics, rules, alert state |
| Alertmanager | http://localhost:9093 | Routing, silences |
| orders-api | http://localhost:8000/docs | Demo service; `/metrics` is what Prometheus scrapes |

All ports bind to `127.0.0.1`. Nothing is exposed to the network.

## What is in it

### Instrumented service (`app/`)

A small FastAPI orders service that exposes **RED metrics** (Rate, Errors, Duration):

- `http_requests_total{method, route, status}` — the **route template** (`/api/orders/{order_id}`), never the raw
  path, so label cardinality stays bounded. Unknown URLs are grouped as `route="other"`.
- `http_request_duration_seconds` histogram with buckets placed around the 300 ms objective, so the p95 estimate is
  precise where the alert threshold is.
- In-flight gauge, a business counter (`orders_created_total{channel}`), build info, and process metrics.
- Metrics are recorded in a `finally` block, so exceptions are counted too.
- **Chaos switch:** `POST /admin/chaos` (requires `X-Admin-Token`) injects errors and latency into `/api` routes at
  runtime. Injection runs after routing, so injected failures carry the real route label.

A load generator sends Poisson-distributed traffic with a slow 10-minute wave and a realistic mix: creates, lists,
lookups (some for orders that do not exist, giving 404s) and the occasional unknown URL.

### SLOs and alerting (`prometheus/`)

| Objective | Target | Measured as |
|---|---|---|
| Availability | 99.5% of `/api` requests over 30 days | non-5xx / all (404 does not count against it) |
| Latency | p95 under 300 ms | histogram quantile over 5 minutes |

Alerts use **multi-window, multi-burn-rate** rules from the Google SRE Workbook rather than "error rate > X%":

| Alert | Fires when | Severity |
|---|---|---|
| `ErrorBudgetBurnFast` | error ratio > 14.4 × budget in **both** the last 1 h and 5 min | critical |
| `ErrorBudgetBurnSlow` | > 6 × budget in both the last 6 h and 30 min | warning |
| `HighLatencyP95` | p95 > 300 ms for 10 min | warning |
| `TargetDown` | a scrape target is unreachable for 2 min | critical |
| `HostHighCPU`, `HostMemoryLow`, `HostDiskWillFillIn24h` | host resources (the disk alert uses `predict_linear`) | warning |

The long window shows the problem is real and significant; the short window makes the alert resolve minutes after
the fix instead of an hour later. A 4-minute blip does not page anyone — and there is a test that proves it.

**Recording rules** precompute every ratio and percentile the alerts and dashboards use
(`job:slo_errors_per_request:ratio_rate1h`, `job:http_request_duration_seconds:p95_5m`, ...). The ratio is written as
`1 - good/total` so it is `0`, not "no data", before the first error.

**Alert unit tests** (`prometheus/tests/rules_test.yml`, run with `promtool test rules`) feed synthetic series and
assert exactly which alerts fire and when:

- sustained 10% errors → fast page and slow warning
- a 4-minute error spike → no page
- 404s only → no alert, error budget stays at 100%
- slow responses → latency alert after 10 minutes, not before
- a target going down → alert after 2 minutes, not before
- low memory → host warning

### Alertmanager (`alertmanager/`)

Groups alerts by `alertname` and `job`, sends critical alerts faster and repeats them more often, and **inhibits**
noise: while `TargetDown` fires, the SLO alerts for the same job are suppressed (they would only repeat the root
cause), and a fast-burn page suppresses the slow-burn warning. Notifications go to a small webhook receiver that
prints them; replace it with Slack, e-mail or any other receiver in one block.

### Grafana (`grafana/`)

Datasources and dashboards are **provisioned from files**, so a fresh `docker compose up` shows the same thing every
time and dashboards are reviewed in pull requests like code.

- **Orders API — SLO & RED**: availability, p95, error budget left, burn rate, chaos indicator; error ratio against
  the burn-rate thresholds; p50/p95/p99; traffic by route and status; orders per channel.
- **Host**: CPU, memory, disk, network and uptime from node-exporter.

Every alert links to a section of the [runbook](docs/runbook.md): what it means, how to confirm it, what to do.

## Try it

Requirements: Docker with Compose v2.

```bash
cp .env.example .env              # optional: change passwords and the admin token
docker compose up -d --build --wait
```

Open Grafana at http://localhost:3000. Then break things:

| Command | What you should see |
|---|---|
| `make chaos-on` | error ratio jumps; `ErrorBudgetBurnFast` is pending, then firing after 2 min; alert-sink prints it |
| `make chaos-slow` | p95 climbs above 300 ms; `HighLatencyP95` fires after 10 min |
| `docker compose stop orders-api` | `TargetDown` fires; SLO alerts are inhibited |
| `make chaos-off` / `docker compose start orders-api` | alerts resolve, alert-sink prints `RESOLVED` |

Without `make` (Windows): use the `curl` lines from the [Makefile](Makefile), e.g.

```bash
curl -X POST localhost:8000/admin/chaos -H "X-Admin-Token: dev-admin-token" -H "Content-Type: application/json" -d "{\"error_rate\":0.3,\"latency_ms\":0}"
```

Edited a rule? `make check` validates everything with the official images, and `make reload` applies it without a
restart.

## CI

GitHub Actions runs three jobs on every push:

1. **App** — ruff and pytest for the service, load generator and webhook receiver.
2. **Config** — `promtool check config`, `promtool test rules`, `amtool check-config`, dashboard JSON checks.
3. **Smoke** — starts the whole stack with Compose and runs [`scripts/smoke.sh`](scripts/smoke.sh): all targets up,
   recording rules producing data, dashboards and datasource healthy in Grafana, then it injects failures and waits
   until `ErrorBudgetBurnFast` reaches the webhook — the full path from metric to notification.

## Project layout

```
app/                      orders-api, load generator, webhook receiver (+ tests, Dockerfile)
prometheus/
  prometheus.yml          scrape targets
  rules/recording.yml     RED and SLO recording rules
  rules/alerts.yml        alert rules
  tests/rules_test.yml    promtool unit tests
alertmanager/             routing and inhibition
grafana/
  provisioning/           datasources and dashboard provider
  dashboards/             dashboard JSON
docs/runbook.md           one section per alert
scripts/smoke.sh          end-to-end test of a running stack
```

## Limitations

- Single-node, local setup: no high availability, no long-term storage (Thanos/Mimir), no TLS. It is a
  reproducible lab and a reference for rules and dashboards, not a production deployment.
- On Docker Desktop (Windows/macOS) node-exporter reports the Docker VM, not the host operating system.
- Logs and traces are out of scope; the natural next step is Loki and OpenTelemetry/Tempo.

## Türkçe özet

Tek komutla çalışan, eksiksiz bir izleme (monitoring) ortamı: Prometheus, Alertmanager, Grafana ve node-exporter,
metrik üreten örnek bir FastAPI servisini izliyor. Uyarılar basit "hata oranı %X'i geçti" kuralları yerine
**SLO ve hata bütçesi** üzerine kurulu: Google SRE kitabındaki çok pencereli yanma hızı (burn rate) yöntemiyle, hem
son 1 saatte hem son 5 dakikada bütçe 14 kat hızlı harcanıyorsa sayfa açılıyor; 4 dakikalık kısa bir sıçrama kimseyi
uyandırmıyor. Kuralların ne zaman tetiklendiği `promtool` birim testleriyle doğrulanıyor. Alertmanager uyarıları
grupluyor, kritikleri ayrı yönlendiriyor ve kök neden varken (hedef çökmüş) gereksiz uyarıları bastırıyor.
Grafana panoları ve veri kaynakları dosyadan kuruluyor; her uyarının çalıştırma kılavuzunda (runbook) bir bölümü var.
`make chaos-on` ile servise bilerek hata enjekte edip uyarının bildirime ulaşmasını izleyebilirsiniz. CI, tüm ortamı
Compose ile ayağa kaldırıp metrikten bildirime kadar uçtan uca test ediyor.

## License

MIT

# Runbook

One section per alert: what it means, how to confirm it, what to do. Alert annotations link here.

## ErrorBudgetBurnFast

**Meaning:** in both the last hour and the last 5 minutes, more than 7.2% of `/api` requests returned 5xx
(14.4 × the 0.5% budget). At this rate the 30-day error budget is gone in about two days. Severity: critical.

**Confirm:** Grafana → *Orders API — SLO & RED* → "Responses by status" and "Error ratio vs. burn-rate thresholds".
Which route? `sum by (route) (job_route_status:http_requests:rate5m{status=~"5.."})` in Prometheus.

**Act:**
1. Was there a deploy or config change in the last hour? Roll it back first, investigate after.
2. Is chaos on? The *Chaos* stat shows it; `make chaos-off`.
3. Check dependencies (database, downstream APIs) and the app logs: `docker compose logs orders-api`.

The alert resolves a few minutes after the error rate drops, because the 5-minute window recovers quickly.

## ErrorBudgetBurnSlow

**Meaning:** over 6 hours and the last 30 minutes, more than 3% of requests failed (6 × budget).
Not an emergency, but left alone it uses the monthly budget in about five days. Severity: warning.

**Act:** look for a slowly rising error rate on one route, a flaky dependency, or a bad release that only affects
part of the traffic. Open a ticket; it should be fixed within working hours.

## HighLatencyP95

**Meaning:** the 95th percentile of `/api` request duration has been above 300 ms for 10 minutes.

**Confirm:** "p95 latency by route" shows which endpoint is slow; "In-flight requests" rising at the same time
means requests are queuing.

**Act:** check CPU on the *Host* dashboard, recent changes to slow endpoints, and injected latency (`make chaos-off`).

## TargetDown

**Meaning:** Prometheus could not scrape a target for 2 minutes. While this fires, SLO and latency alerts for the
same job are inhibited in Alertmanager, because they would only repeat the same root cause.

**Act:** `docker compose ps` — is the container running and healthy? `docker compose logs <service>`.
Prometheus → Status → Targets shows the scrape error.

## HostHighCPU

**Meaning:** CPU above 90% for 15 minutes. **Act:** find the process (`docker stats`, `top`); lower `LOADGEN_RPS`.

## HostMemoryLow

**Meaning:** less than 10% memory available for 10 minutes. **Act:** `docker stats` for the largest container;
the out-of-memory killer is the next step if nothing changes.

## HostDiskWillFillIn24h

**Meaning:** a filesystem is more than 80% full and, at the rate of the last 6 hours, will be full within a day.
**Act:** `docker system df`; prune unused images and volumes; check Prometheus retention (30 days by default).

.PHONY: up down logs ps smoke chaos-on chaos-slow chaos-off reload check test

TOKEN ?= dev-admin-token
PROM_IMAGE := prom/prometheus:v3.5.0
AM_IMAGE := prom/alertmanager:v0.28.1

up:            ## build and start everything
	docker compose up -d --build --wait
	@echo "Grafana http://localhost:3000  Prometheus http://localhost:9090  Alertmanager http://localhost:9093"

down:          ## stop (keeps data volumes; use `docker compose down -v` to wipe)
	docker compose down

logs:
	docker compose logs -f alert-sink

ps:
	docker compose ps

smoke:
	bash scripts/smoke.sh

chaos-on:      ## 30% of /api requests fail -> fast-burn page within a few minutes
	curl -fsS -X POST localhost:8000/admin/chaos -H "X-Admin-Token: $(TOKEN)" -H 'Content-Type: application/json' -d '{"error_rate":0.3,"latency_ms":0}'

chaos-slow:    ## add ~400 ms per request -> latency alert after 10 minutes
	curl -fsS -X POST localhost:8000/admin/chaos -H "X-Admin-Token: $(TOKEN)" -H 'Content-Type: application/json' -d '{"error_rate":0,"latency_ms":400}'

chaos-off:
	curl -fsS -X POST localhost:8000/admin/chaos -H "X-Admin-Token: $(TOKEN)" -H 'Content-Type: application/json' -d '{"error_rate":0,"latency_ms":0}'

reload:        ## apply edited Prometheus rules without a restart
	curl -fsS -X POST localhost:9090/-/reload

check:         ## validate configs and run the alert unit tests (needs only Docker)
	docker run --rm -v "$(CURDIR)/prometheus:/p:ro" -w /p --entrypoint promtool $(PROM_IMAGE) check config prometheus.yml
	docker run --rm -v "$(CURDIR)/prometheus:/p:ro" -w /p --entrypoint promtool $(PROM_IMAGE) test rules tests/rules_test.yml
	docker run --rm -v "$(CURDIR)/alertmanager:/a:ro" --entrypoint amtool $(AM_IMAGE) check-config /a/alertmanager.yml

test:          ## app unit tests
	cd app && uv run pytest -q

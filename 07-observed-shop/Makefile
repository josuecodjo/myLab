# Observed Shop, local loop. `make help` lists the targets.
SHOP  := http://localhost:8080/api/admin
POST  := curl -s -X POST

help:  ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-22s %s\n", $$1, $$2}'

up:  ## build and start everything (shop :8080, Grafana :3000, Prometheus :9090)
	docker compose up -d --build
down:  ## stop and delete everything, data included
	docker compose down -v
dashboard:  ## regenerate the Grafana dashboard JSON
	python3 scripts/build-dashboard.py

# --- otelsight: the collector pipeline tests live in argocd-apps/tests/otelsight.
# Both targets expect argocd-apps next to myLab (as render-k8s.py does) and run
# otelsight from its container, pinned to the release CI uses.
WORKSPACE := $(abspath ../..)
OTELSIGHT := docker run --rm -v $(WORKSPACE):/w -w /w ghcr.io/otelsight/otelsight:0.1.3
GATEWAY   := argocd-apps/declarative/apps/observability-pipeline/collector-gateway.yaml\#otel-gateway
FIXTURES  := argocd-apps/tests/otelsight/fixtures

# The cluster gateway is the base, this local collector the head: what the
# output lists is how local differs from the cluster. Only metrics and logs are
# compared (the trace pipelines are shaped differently on purpose), and the
# servicegraph connector, which otelsight does not support, is left out.
otelsight-drift:  ## show how this local collector's output differs from the cluster gateway's
	$(OTELSIGHT) diff --base-config '$(GATEWAY)' \
	  --config myLab/07-observed-shop/config/otel-collector.yaml \
	  --fixtures '$(FIXTURES)/*.otlp.json' \
	  --set 'service::pipelines::traces/derive::exporters=[spanmetrics]' \
	  --set 'service::pipelines::traces::exporters=[spanmetrics]' \
	  --pipeline metrics --pipeline logs

# Re-record the fixtures from this stack (run `make up` first; run a scenario
# meanwhile for error spans). The collector restarts with a copy of its input
# sent to otelsight record, and is restored afterwards. The fixtures need the
# k8s.* attributes added before use: see argocd-apps/tests/otelsight/README.md.
otelsight-record:  ## record 4 minutes of traffic as otelsight fixtures, into ./otelsight-recording
	mkdir -p otelsight-recording
	$(OTELSIGHT) fanout --config myLab/07-observed-shop/config/otel-collector.yaml \
	  --endpoint otelsight-record:4317 --insecure -o myLab/07-observed-shop/otelsight-recording/fanout.yaml
	docker rm -f otelsight-record >/dev/null 2>&1 || true
	docker run -d --name otelsight-record --network 07-observed-shop_default --network-alias otelsight-record \
	  -v $(CURDIR)/otelsight-recording:/out ghcr.io/otelsight/otelsight:0.1.3 \
	  record --out-dir /out --grpc 0.0.0.0:4317 --http "" --duration 4m --samples 300
	printf 'services:\n  otel-collector:\n    command: ["--config=/etc/otelcol/config.yaml", "--config=/etc/otelcol/fanout.yaml"]\n    volumes:\n      - "./config/otel-collector.yaml:/etc/otelcol/config.yaml:ro"\n      - "./otelsight-recording/fanout.yaml:/etc/otelcol/fanout.yaml:ro"\n' > otelsight-recording/override.yml
	docker compose -f docker-compose.yml -f otelsight-recording/override.yml up -d otel-collector
	docker wait otelsight-record
	docker logs otelsight-record | tail -6
	docker rm otelsight-record >/dev/null
	docker compose up -d otel-collector

load-%:  ## set synthetic traffic, e.g. make load-15 (visits/s)
	@$(POST) "$(SHOP)/load?rps=$*"; echo

scenario-bad-release:  ## A: deploy orders 1.5.0 (N+1 query) locally
	./scenarios/bad-release.sh
scenario-bad-release-rollback:  ## A: back to 0.1.0
	./scenarios/bad-release.sh --rollback
scenario-lock:  ## B: nightly report locks inventory rows for 2 minutes
	@$(POST) "$(SHOP)/lock?seconds=120"; echo
scenario-cache:  ## C: shrink Redis below its own usage
	@$(POST) "$(SHOP)/cache?enabled=true"; echo
scenario-cache-fix:
	@$(POST) "$(SHOP)/cache?enabled=false"; echo
scenario-backlog:  ## D: carrier API +1.5 s per label
	@$(POST) "$(SHOP)/slow?ms=1500"; echo
scenario-backlog-fix:
	@$(POST) "$(SHOP)/slow?ms=0"; echo
scenario-fx:  ## E: route EUR to the legacy FX provider
	@$(POST) "$(SHOP)/fx?enabled=true"; echo
scenario-fx-fix:
	@$(POST) "$(SHOP)/fx?enabled=false"; echo

who-holds-the-lock:  ## B: ask Postgres who is blocking whom
	@docker compose exec -T postgres psql -U shop -d shop -c \
	  "SELECT pid, application_name, state, wait_event_type, pg_blocking_pids(pid) AS blocked_by, left(query, 60) AS query \
	   FROM pg_stat_activity WHERE datname = 'shop' AND (wait_event_type = 'Lock' OR application_name = 'nightly-report');"

.PHONY: help up down dashboard scenario-bad-release scenario-bad-release-rollback scenario-lock scenario-cache \
        scenario-cache-fix scenario-backlog scenario-backlog-fix scenario-fx scenario-fx-fix who-holds-the-lock

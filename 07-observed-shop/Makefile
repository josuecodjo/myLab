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

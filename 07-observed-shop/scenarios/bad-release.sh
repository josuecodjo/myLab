#!/usr/bin/env bash
# Scenario A, locally: build orders with scenarios/bad-release.patch applied and
# swap it in as version 1.5.0. `--rollback` puts 0.1.0 back.
#
# Locally there is no canary and nothing rolls back on its own: this shows the
# SYMPTOM and the trace (an N+1 ladder of SELECT ... FROM reviews). The
# self-healing half -- Kargo promotes it, the canary analysis fails, Argo
# Rollouts aborts -- is the cluster walkthrough in README.md.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

if [[ "${1:-}" == "--rollback" ]]; then
  docker compose up -d --no-build orders
  echo "orders is back on 0.1.0"
  exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R "$SHOP_SRC"/. "$work"/
patch -d "$work" -p1 < "$SHOP_SRC/scenarios/bad-release.patch"
docker build -q --target dev --build-arg APP_VERSION=1.5.0 -t observed-shop:1.5.0-bad "$work" >/dev/null
ORDERS_IMAGE_TAG=1.5.0-bad ORDERS_VERSION=1.5.0 docker compose up -d --no-build orders
echo "orders now runs 1.5.0 (SHOP-142: live ratings on order lines). Watch p95 by service.version."

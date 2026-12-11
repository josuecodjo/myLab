# 07 — Observed Shop: observability and self-healing on a real app

A small shop with a real Postgres, Redis and RabbitMQ, a UI, and five ways to
break it. It is observed by an OpenTelemetry pipeline and delivered through
the platform's golden path, and a bad release is rolled back without anyone
touching it.

This directory is the walkthrough, and it ties together pieces that live in
three repositories:

| What | Where | Role |
|---|---|---|
| The app (one image, five roles) | `cgi-devsecops/apps/observed-shop` | built by the golden-path CI from its `ci-manifest.yml` |
| Observability in the golden chart | `cgi-devsecops/common/cd/charts/app-template-chart` (1.4.0) | `observability.enabled`, span-metrics canary analysis, `secretEnvFrom` |
| Deployment, data services, Kargo | `cgi-devsecops/apps/apps-deploy-argo` | `apps/observed-shop-*`, `platform/data/observed-shop`, `platform/kargo/observed-shop` |
| Telemetry runtime | `argocd-apps` (this lab's catalog) | OTel Operator, collectors, Tempo, Loki, Prometheus/Grafana wiring |
| Local loop, scenarios, this guide | here | docker-compose with the same pipeline shape |

It follows on from [06-observability](../06-observability/README.md), whose
last step ("Where this goes next") asks for exactly this: the in-cluster
pipeline, deployed through the GitOps catalog, with an instrumented app.

---

## The system

```
 browser ──► storefront ──► orders ──► payment ──► fx-v2 / fx-legacy   (simulated peers)
 (spans)        │             │ ├────► Postgres   (catalogue, orders, inventory row locks)
                │             │ ├────► Redis      (catalogue cache)
                │             │ └────► RabbitMQ ──► worker ──► carrier-api, Postgres
                └─ /admin: demo control panel        (trace context travels in the message)

 every pod ─OTLP─► collector ─► spanmetrics + servicegraph ─► Prometheus  (RED metrics, exemplars)
                       │     └► Tempo  (traces)
 stdout ──────────────►└───────► Loki   (logs, carrying trace_id)
```

- **One image, five roles** (`SHOP_SERVICE` = storefront, orders, payment,
  worker, loadgen). One build, one version, one Kargo freight: the whole
  product is promoted together.
- **No telemetry code or config in the image.** The code calls
  `opentelemetry-api` (a no-op on its own) to add business attributes:
  `customer.id`, `customer.tier`, `order.id`, `fx.currency`. In the cluster the
  OpenTelemetry Operator injects the SDK. Locally, the `dev` image target adds it.
- **The browser is instrumented** (`shop/static/tracing.js`, about 80 lines,
  no SDK). A trace starts at the user's click, and the `traceparent` header it
  sends makes every server span a child of that click.
- **Every page links to its own trace** in Grafana, in the footer.
- **RED metrics come from spans**, with `service.version` as a dimension.
  That one label is what lets a canary be judged against the old version.

---

## Part 1 — Local loop (no cluster needed)

```bash
cd 07-observed-shop
make up                 # builds from ../../cgidevsecops/cgi-devsecops/apps/observed-shop (see .env)
```

| | |
|---|---|
| Shop | http://localhost:8080 (cart, checkout, order tracking) |
| Demo control | http://localhost:8080/admin |
| Grafana | http://localhost:3000, home dashboard **Observed Shop** |
| Prometheus alerts | http://localhost:9090/alerts |
| RabbitMQ | http://localhost:15672 (shop / shop-local-only) |

The first start seeds 3M reviews (about 15 s), then loadgen sends about 4
visits/s. Give it two minutes for a baseline. On this machine the baseline was
p95 ≈ 70 ms and 0% errors.

Place an order yourself, open the order page, and click the trace link. The
trace starts with the **browser** span (`click checkout`), then goes through
storefront → orders → Postgres/Redis → payment → RabbitMQ → worker.

### The five scenarios

Each one is one command (or one button on `/admin`). Only A changes code; the
others change the *environment* the code runs in, as a batch job or a config
change would. The numbers are what this exact setup measured.

| | Scenario | Trigger | What monitoring sees | What finds the cause |
|---|---|---|---|---|
| **A** | Bad release: N+1 query | `make scenario-bad-release` | orders p95 **74 → 386 ms**, **0 errors**. Error alerts stay silent | the trace: four `SELECT round(avg(rating))…` spans in a row, ~50 ms each |
| **B** | Nightly report locks inventory | `make scenario-lock` | checkout p95 **2.5 s**, `CheckoutLatencyHigh` fires, 0 errors | the long `UPDATE inventory` span; then `make who-holds-the-lock` names `nightly-report` |
| **C** | Redis shrunk below its own usage | `make scenario-cache` | catalogue p95 **1.9 s**, hit ratio **0**, `CatalogueCacheIneffective` | Redis `SET` spans failing with OOM, and every catalogue span has `cache.hit=false` |
| **D** | Carrier API slow, queue grows | `make scenario-backlog` | checkout p95 **unchanged (91 ms)**, queue **317**, `FulfilmentBacklog` | the gap between the publish and consume spans in one trace |
| **E** | EUR routed to a legacy FX provider | `make scenario-fx` | **~8–9%** checkouts fail, `CheckoutErrorBudgetBurnFast` pages | TraceQL, below |

Undo with the matching `-fix` / `-rollback` target, or the Restore buttons.

### The scenario E walkthrough (about 10 minutes)

1. **Break it**: `make scenario-fx`. Don't say what changed.
2. **Monitoring: "something is wrong."** Within about two minutes the error
   budget burn rate is above 14x and `CheckoutErrorBudgetBurnFast` fires. An
   orange **Config change** marker sits on every panel where it started.
   *What changed?* is the first question in any incident.
3. **Where?** On the service map, the edge `payment → fx-legacy.internal`
   appears, red. Nobody drew this diagram: it comes from real requests.
4. **Metrics → trace.** On the p95 panel, click a high exemplar dot →
   *Query with Tempo*. The time is in `fx.convert`, `fx.provider =
   fx-legacy.internal`, timed out after 2000 ms.
5. **Trace → logs.** On that span, *Logs for this span*: only that request's
   lines, across services.
6. **Prove the pattern** (Explore → Tempo → TraceQL). Measured over 10 minutes:

   | Query | Result |
   |---|---|
   | `{ status = error && span.fx.currency = "EUR" }` | 67 traces |
   | `{ status = error && span.fx.currency != "EUR" }` | **0**: only EUR fails |
   | `{ span.fx.provider = "fx-legacy.internal" }` | 165: every slow request uses it |
   | `{ resource.service.name = "storefront" && status = error } \| select(span.customer.id, span.customer.tier)` | who is affected, enterprise accounts included |

7. **Fix and verify**: `make scenario-fx-fix`. The alerts resolve, and the
   same telemetry confirms the fix.

`currency`, `fx.provider` and `customer.id` are **not** metric labels: they
are high-cardinality, and expensive in a metrics store. The dashboard can
only show the symptom. The answer is in per-request data that you can query
afterwards without knowing the question in advance.

### Things the local loop found that were not planned

Kept here because they are the point of observability:

- **A deadlock between concurrent checkouts.** It showed up in the first
  minute of load as `UPDATE` error spans. Two orders locked the same
  inventory rows in different orders. The fix sorts the items by product id
  before locking (`orders.py`).
- **Every loadgen thread died silently.** During an orders restart,
  `/api/products` returned an error object, `random.sample` raised a
  non-HTTP exception, and the threads exited. The only symptom was that
  traffic stopped and the graphs went flat. A quiet dashboard is not a
  healthy system.
- **The collector's own metrics changed names.** Collector 0.115 exports
  `otelcol_receiver_accepted_spans` without `_total`. The pipeline panel and
  `TelemetryExportFailing` would have been blind. Both now match either
  spelling.
- **The bad release needed a real dataset to show up.** With 300k reviews the
  N+1 query cost about 20 ms, too little for a canary to judge. With 3M it
  costs about 90 ms per line.

---

## Part 2 — In the cluster

### Install order

1. **Telemetry runtime** (argocd-apps, already in `base-apps/values.yaml`):
   - `opentelemetry-operator` and `cloudnative-pg` (wave 0)
   - `tempo` and `loki` (wave 1)
   - `observability-pipeline` (wave 2): collectors, `Instrumentation`
     `observability/python`, OTLP ingress `otel.prod.lab`, the SLO rules and
     the dashboard

   kube-prometheus-stack now stores exemplars, selects monitors and rules from
   every namespace, and has Tempo and Loki datasources with the same uids as
   the local stack.
2. **Golden chart 1.4.0** published to the releases registry (its CI does
   this on tag).
3. **The product.** Create the GitLab project `apps/observed-shop` from
   `cgi-devsecops/apps/observed-shop`. Regenerate the placeholder id in
   `ci-manifest.yml` with `ci-cli init`. The pipeline builds the image into
   the snapshots registry.
4. **apps-deploy-argo**: the five `apps/observed-shop-*` directories, the
   `observed-shop` AppProject, `platform/data/observed-shop` (per-cluster
   data services) and `platform/kargo/observed-shop`.

Add to `/etc/hosts` (and to CoreDNS if pods must resolve them):
`shop-storefront-argo-dev-01.prod.lab`, `otel.prod.lab`, `grafana.prod.lab`.

**Done when:** Argo CD shows the five `observed-shop-*-argo-dev-01` apps
Healthy. An order placed at `https://shop-storefront-argo-dev-01.prod.lab`
gives a trace that starts with the browser span and carries `k8s.*`
attributes, and its log lines in Loki carry the same `trace_id`.

### What the platform gives a product for one key

`observability.enabled: true` in a product's values. The chart then adds:

- the Operator annotation `inject-python: observability/python`;
- `OTEL_SERVICE_NAME` (labels.name);
- `OTEL_RESOURCE_ATTRIBUTES`: `service.namespace` (labels.si),
  `service.version` (image.tag), `deployment.environment`, `team`.

The agent DaemonSet adds Kubernetes metadata to the logs and lifts
`trace_id` onto each record, so logs and traces line up with no code
change. This is the answer to 06's "Step 4 wall".

### Scenario A in the cluster: self-healing

```
git apply scenarios/bad-release.patch   # in apps/observed-shop
git commit -am "SHOP-142: live ratings on order lines" && git tag v1.5.0 && push
```

1. CI builds `observed-shop:1.5.0-…` into snapshots. Kargo's `snapshots`
   Warehouse picks it up, and `argo-dev-01` auto-promotes: **one commit**
   updates five `image.yaml` files, then all five Applications sync.
2. orders' Rollout starts a canary: one pod of three on 1.5.0. The analysis
   queries the **new version only**:

   ```promql
   histogram_quantile(0.95, sum by (le) (rate(traces_span_metrics_duration_milliseconds_bucket{
     service_name="orders", service_namespace="shop", service_version="1.5.0",
     k8s_namespace_name="argo-dev-01", span_kind="SPAN_KIND_SERVER"}[1m])))
   ```

   Locally this exact query returned **372 ms** for 1.5.0 against a 250 ms
   limit, and **67 ms** for 0.1.0.
3. The analysis fails, and **Argo Rollouts aborts**: the canary pod is scaled
   away and the stable 0.1.0 pods never stopped serving. Nobody acted.
4. orders goes Degraded, so Kargo's `argocd-update` step fails, the freight
   is never verified, and pp-01 and prod-01 never receive it.
5. Open the canary's traces (filter `service.version = 1.5.0`) to show *why*:
   the N+1 ladder.

Git still says 1.5.0 for argo-dev-01 while the cluster runs 0.1.0. Close the
loop by promoting the previous freight in Kargo (or reverting the commit).
Argo Rollouts heals the runtime; Git is still yours to put right.

A release that passes every canary still has to pass **`shop-slo`**
(`platform/kargo/observed-shop/verification.yaml`): three minutes of checkout
success ≥ 98%, checkout p95 ≤ 800 ms and order reads p95 ≤ 250 ms in that
namespace. Unlike the canary, *no data* fails here: after a promotion with
synthetic traffic running, silence means the telemetry is broken.

---

## Runbooks

The alerts' `runbook_url` points here.

### Runbook: checkout errors
1. Service map: which edge is red?
2. Explore → Tempo → `{ status = error }`, then group by an attribute until
   one value explains all of them (`span.fx.currency`, `span.customer.tier`,
   `resource.service.version`).
3. Check the **Config change** and **Deploys** markers: did something change
   when it started?

### Runbook: checkout latency
1. On the p95 panel, click a high exemplar dot. Which span holds the time?
2. A DB span (`UPDATE inventory`) that is slow but cheap is waiting, not
   working: run `make who-holds-the-lock` (locally), or the same
   `pg_stat_activity` query with `kubectl cnpg psql observed-shop-db -n <ns>`.
3. Is it one version only? Look at *p95 by service.version*.

### Runbook: fulfilment backlog
Queue depth up, HTTP fine: the delay is after the response. Find a recent
trace and compare the publish and consume span times. Then check the
worker's `carrier.create_label` span duration.

### Runbook: cache
Hit ratio near 0 and catalogue latency up: look at the Redis `SET` spans for
errors, and at `redis_memory_max_bytes` against used memory.

---

## Files

```
docker-compose.yml        the local loop (dev image target, same pipeline shape)
config/otel-collector.yaml   local collector (cluster: argocd-apps .../observability-pipeline)
config/rules/shop-slo.yml    SLO recording rules and burn-rate alerts, local AND cluster
config/grafana/           datasources (uids prometheus/tempo/loki) and the dashboard
scripts/build-dashboard.py   generates the dashboard JSON
scripts/render-k8s.py     wraps the rules and dashboard for the cluster (PrometheusRule, ConfigMap)
scenarios/bad-release.sh  scenario A locally: patch, build, swap orders
Makefile                  make help
```

After editing the rules or the dashboard: `make dashboard && python3
scripts/render-k8s.py`, then commit in both repos.

The rules and dashboard are shared, but the two collectors are not: this one
and the cluster gateway are separate configs. The cluster gateway's output is
tested with [otelsight](https://otelsight.io) on every pull request in
argocd-apps (`tests/otelsight/`). Two targets connect this local loop to it:

- `make otelsight-drift` compares this collector's span metrics and logs with
  the cluster gateway's. Today it reports one difference: no
  `k8s.namespace.name` dimension here.
- `make otelsight-record` re-records the test fixtures from this stack.

## Known gaps

- **Placeholders.** The `image.yaml` tags in apps-deploy-argo point at images
  that do not exist until the first build and promotion (ImagePullBackOff
  until then). The `ci-manifest.yml` id is a placeholder too.
- **Is apps-deploy-argo's hub this k3s?** Its clusters are named
  `eks-*-homelab-01` and use `*.prod.lab`. This setup assumes they are, or
  can point at, this lab's hub.
- **Untested on a live cluster.** Everything here was validated offline:
  rendering, schemas, policies, collector config validation, and a parsing
  test of the agent. The in-cluster run itself has not been done yet. Watch
  for two things:
  - the Operator's init container under the `restricted` Pod Security level;
  - Kargo's handling of a paused Rollout during `argocd-update`.
- **Tail sampling is set to keep 100%** so every exemplar opens a trace.
  Lower it in `collector-gateway.yaml` to see the cost lever.
- **Burn-rate windows are compressed** for the demo (see the rules file header).
- **Redis and RabbitMQ use emptyDir** in the cluster: the cache and queue are
  rebuildable, but a restart drops queued orders.
- **The Prometheus address** is set in the shop's tier values. It belongs in
  the ApplicationSet's `valuesObject`, which has to wait until every product
  is on chart ≥ 1.4.0.

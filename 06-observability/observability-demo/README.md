# From monitoring to observability: a minimal demo

**Monitoring tells you *that* something is wrong. Observability lets you find *why*, including causes nobody planned a dashboard for.**

```
loadgen ──► frontend ──► payment ──► (fx provider, simulated)
               │            │
               └── OTLP ────┴──► OTel Collector ──► Tempo   (traces)
                                       │      └──► Loki    (logs, with trace_id)
                                       ├─ spanmetrics ──► Prometheus (RED metrics + exemplars)
                                       └─ servicegraph ─► Prometheus (dependency map)
                                                                │
                                              Grafana ◄─────────┘  metrics ⇄ traces ⇄ logs linked
```

The apps are plain Flask, auto-instrumented with OpenTelemetry (no vendor SDK). Metrics are **derived from traces**, so every data point can point back to a real request (exemplar).

## Run

```bash
make up        # docker compose up -d --build
# Grafana: http://localhost:3000 (no login), Prometheus alerts: http://localhost:9090/alerts
```

Let it run for about 2 minutes to get a healthy baseline.

## The demo script (about 10 minutes)

### 1. Break something
```bash
make break     # a "config change" in payment
```
Don't tell the audience what changed. That is the mystery.

### 2. Monitoring: "something is wrong"
- **Prometheus alerts**: `CheckoutErrorRateHigh` and `CheckoutLatencyHigh` turn pending, then firing.
- **Grafana dashboard**: error rate goes red, p95 jumps to about 2 s. An orange **"Config change"** marker sits on every panel right where it started. *What changed?* is the first question in any incident, and the platform answers it before anyone asks.
- **Frontend logs**: `checkout failed: payment service error: 500 Server Error`.

Talking point: *we know it's checkout, maybe payment. We don't know which requests, which customers, or why. Restart it? Roll back? We'd be guessing.*

### 3. Where in the system? The service map
The **Service map** panel (built from traces, no config) now has a red edge: `payment → fx-legacy.internal`. Healthy traffic goes `payment → fx-v2.internal`. The FX provider and the database are not instrumented; they show up because the calls to them are client spans with `peer.service` / `db.system`.

Talking point: *a new dependency appeared during the incident. Nobody drew this diagram, it was derived from real requests.*

### 4. Observability: metrics → trace
In the **latency panel**, click a **high exemplar dot** and choose **Query with Tempo**. The trace shows:

```
POST /checkout (frontend)            2.0s  ERROR
 └ POST (http client)                2.0s
    └ POST /charge (payment)         2.0s  ERROR
       └ fx.convert                  2.0s  ERROR
            fx.currency = EUR
            fx.provider = fx-legacy.internal
            exception: FX provider fx-legacy.internal timed out after 2000ms
```
The time is spent in the FX call, which goes to a **legacy provider**.

### 5. Trace → logs
On the `fx.convert` span, click **Logs for this span**. You see only the logs of *that request*, across both services:
`charge failed customer=cust-006 currency=EUR provider=fx-legacy.internal reason=... timed out after 2000ms`

(The reverse works too: in the dashboard's error-logs panel, expand a line and click **View trace**. From any span, **Related metrics** jumps back to that service's request rate and latency.)

### 6. Prove the pattern, not just one example
**Explore → Tempo → TraceQL**:

| Query | Result |
|---|---|
| `{ status = error }` | All failing requests |
| `{ status = error && span.fx.currency != "EUR" }` | **Empty**: only EUR fails |
| `{ span.fx.provider = "fx-legacy.internal" }` | Every slow request uses the legacy provider |
| `{ span.fx.currency = "CAD" }` | CAD also goes through FX and is fast, so FX itself isn't the problem |
| `{ resource.service.name = "frontend" && status = error } \| select(span.customer.id, span.customer.tier)` | **Who** is affected: only EUR-paying customers, including enterprise accounts (`cust-005`, `cust-006`) |

**Root cause:** a config change routed EUR conversions to `fx-legacy.internal`, which times out about a third of the time. That's about 8% of all checkouts, enough to break the SLO but small enough to disappear in averages.

### 7. Fix and verify
```bash
make fix
```
The alerts resolve and the error rate returns to 0. The same telemetry confirms the fix, and a second "Config change" marker shows when it landed.

### Who watches the pipeline?
The **Telemetry pipeline** panel shows spans received by the collector, sent to Tempo, and failed exports, from the collector's own metrics on `:8888`. If telemetry silently stops, this is the panel that tells you, not an empty dashboard you mistake for a quiet system.

## Why the metrics alone couldn't find this
`currency`, `fx.provider` and `customer.id` are **not metric labels**, on purpose: high-cardinality labels make metric storage expensive. The dashboard could only show the *symptom*. The answer was in high-cardinality, per-request data (span attributes plus correlated logs) that we could query **after the fact**, without knowing the question in advance.

| | Monitoring | Observability |
|---|---|---|
| Question | Is it broken? | Why, and for whom? |
| Data | Pre-aggregated metrics | Traces, logs, metrics linked per request |
| Unknowns | Known unknowns (we wrote the alert) | Unknown unknowns (we didn't predict EUR) |

## Files
```
app/            frontend.py, payment.py (fault lives here), loadgen.py
config/         otel-collector.yaml, prometheus.yml, alerts.yml, tempo.yaml
config/grafana/ datasources (with metrics→traces→logs links), dashboard
```

`make down` removes everything.

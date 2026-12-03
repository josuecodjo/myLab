#!/usr/bin/env python3
"""Generate config/grafana/dashboards/observed-shop.json.

A script rather than hand-edited JSON: the panels read as a list, and the same
output is shipped to the cluster as a ConfigMap (scripts/render-k8s.sh).

    python3 scripts/build-dashboard.py
"""
import json
from pathlib import Path

PROM = {"type": "prometheus", "uid": "prometheus"}
TEMPO = {"type": "tempo", "uid": "tempo"}
LOKI = {"type": "loki", "uid": "loki"}
SM = "traces_span_metrics"
# $namespace: one environment at a time in the cluster. Locally the label is
# absent, and =~".*" also matches a missing label, so the same JSON works.
NS = 'k8s_namespace_name=~"$namespace"'
SERVER = f'span_kind="SPAN_KIND_SERVER",service_name=~"storefront|orders|payment|worker",{NS}'

_id = 0


def pid():
    global _id
    _id += 1
    return _id


def ts(title, targets, x, y, w=8, h=8, unit="short", desc="", exemplars=False, stack=False):
    return {
        "id": pid(), "type": "timeseries", "title": title, "description": desc, "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "fieldConfig": {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 10 if stack else 0,
                                                             "stacking": {"mode": "normal" if stack else "none"}}},
                        "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}},
        "targets": [{"datasource": PROM, "refId": chr(65 + i), "expr": e, "legendFormat": l, "exemplar": exemplars}
                    for i, (e, l) in enumerate(targets)],
    }


def stat(title, expr, x, y, unit, thresholds, desc="", w=6, decimals=None):
    d = {"unit": unit, "thresholds": {"mode": "absolute", "steps": thresholds}, "color": {"mode": "thresholds"}}
    if decimals is not None:
        d["decimals"] = decimals
    return {
        "id": pid(), "type": "stat", "title": title, "description": desc, "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": 4},
        "fieldConfig": {"defaults": d, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background", "graphMode": "area"},
        "targets": [{"datasource": PROM, "refId": "A", "expr": expr}],
    }


def row(title, y):
    return {"id": pid(), "type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}


G, Y, R = "green", "#EAB839", "red"
panels = [
    row("Is it broken? (monitoring)", 0),
    stat("Checkout success (5m)", "1 - shop:checkout_error_ratio:rate5m{%s}" % NS, 0, 1, "percentunit",
         [{"color": R, "value": None}, {"color": Y, "value": 0.99}, {"color": G, "value": 0.995}],
         "SLO: 99.5% of checkouts succeed.", decimals=2),
    stat("Checkout p95", "shop:checkout_latency_p95:2m{%s}" % NS, 6, 1, "ms",
         [{"color": G, "value": None}, {"color": Y, "value": 600}, {"color": R, "value": 1000}]),
    stat("Error budget burn rate (5m)", "shop:checkout_error_ratio:rate5m{%s} / 0.005" % NS, 12, 1, "x",
         [{"color": G, "value": None}, {"color": Y, "value": 6}, {"color": R, "value": 14.4}],
         "1x spends the budget exactly over the SLO window. 14.4x pages.", decimals=1),
    stat("Paid orders waiting for fulfilment", 'sum(rabbitmq_queue_messages_ready{queue="orders.paid"}) or vector(0)', 18, 1, "short",
         [{"color": G, "value": None}, {"color": Y, "value": 20}, {"color": R, "value": 50}]),

    row("Where? (RED per service, from spans)", 5),
    ts("Requests / s by service", [(f'sum by (service_name) (rate({SM}_calls_total{{{SERVER}}}[1m]))', "{{service_name}}")], 0, 6),
    ts("Errors / s by service",
       [(f'sum by (service_name) (rate({SM}_calls_total{{{SERVER},status_code="STATUS_CODE_ERROR"}}[1m]))', "{{service_name}}")], 8, 6),
    ts("p95 latency by service (click a dot: exemplar → trace)",
       [(f'histogram_quantile(0.95, sum by (le, service_name) (rate({SM}_duration_milliseconds_bucket{{{SERVER}}}[1m])))', "{{service_name}}")],
       16, 6, unit="ms", exemplars=True),
    ts("p95 latency by service.version (canary vs stable)",
       [(f'histogram_quantile(0.95, sum by (le, service_name, service_version) (rate({SM}_duration_milliseconds_bucket{{{SERVER}}}[1m])))',
         "{{service_name}} {{service_version}}")], 0, 14, w=12, unit="ms", exemplars=True,
       desc="service.version is a spanmetrics dimension. During a canary, old and new versions appear as separate lines: this is the comparison the AnalysisTemplate makes."),
    {"id": pid(), "type": "nodeGraph", "title": "Service map (derived from traces)", "datasource": TEMPO,
     "gridPos": {"x": 12, "y": 14, "w": 12, "h": 8},
     "targets": [{"datasource": TEMPO, "refId": "A", "queryType": "serviceMap"}]},

    row("Why? (dependencies)", 22),
    ts("Slowest DB statements, p95 (client spans)",
       [(f'topk(5, histogram_quantile(0.95, sum by (le, service_name, span_name) (rate({SM}_duration_milliseconds_bucket{{span_kind="SPAN_KIND_CLIENT",span_name!~"(GET|POST).*",{NS}}}[1m]))))',
         "{{service_name}}: {{span_name}}")], 0, 23, unit="ms", exemplars=True),
    ts("Postgres: locks by mode and longest transaction",
       [('sum by (mode) (pg_locks_count{datname="shop"})', "locks {{mode}}"),
        ('max(pg_stat_activity_max_tx_duration{datname="shop"})', "longest tx (s)")], 8, 23),
    ts("Redis: cache hit ratio and memory",
       [('sum(rate(redis_keyspace_hits_total[1m])) / (sum(rate(redis_keyspace_hits_total[1m])) + sum(rate(redis_keyspace_misses_total[1m])))', "hit ratio"),
        ('redis_memory_used_bytes / 1e6', "used MB"), ('redis_memory_max_bytes / 1e6', "maxmemory MB (0 = unlimited)")], 16, 23),
    ts("RabbitMQ orders.paid: depth and throughput",
       [('sum(rabbitmq_queue_messages_ready{queue="orders.paid"})', "ready"),
        ('sum(rate(rabbitmq_global_messages_received_total[1m]))', "published / s"),
        ('sum(rate(rabbitmq_global_messages_acknowledged_total[1m]))', "acked / s")], 0, 31),
    ts("Calls to uninstrumented peers (service graph edges)",
       [('sum by (client, server) (rate(traces_service_graph_request_total[1m]))', "{{client}} → {{server}}"),
        ('sum by (client, server) (rate(traces_service_graph_request_failed_total[1m]))', "FAILED {{client}} → {{server}}")], 8, 31),
    ts("Telemetry pipeline (who watches the watcher?)",
       [('sum(rate({__name__=~"otelcol_receiver_accepted_spans(_total)?"}[1m]))', "spans received / s"),
        ('sum(rate({__name__=~"otelcol_exporter_sent_spans(_total)?"}[1m]))', "spans sent / s"),
        ('sum(rate({__name__=~"otelcol_exporter_send_failed_spans(_total)?"}[1m]))', "spans FAILED / s")], 16, 31),
    {"id": pid(), "type": "logs", "title": "Errors and warnings, all services (expand a line → View trace)", "datasource": LOKI,
     "gridPos": {"x": 0, "y": 39, "w": 24, "h": 9},
     "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True},
     "targets": [{"datasource": LOKI, "refId": "A",
                  "expr": '{service_name=~"storefront|orders|payment|worker"} | severity_text=~"ERROR|WARNING|WARN"'}]},
]

dashboard = {
    "uid": "observed-shop", "title": "Observed Shop", "tags": ["observed-shop", "slo"],
    "timezone": "browser", "schemaVersion": 39, "refresh": "10s",
    "time": {"from": "now-30m", "to": "now"},
    "annotations": {"list": [
        {"name": "Config change", "enable": True, "iconColor": "orange", "datasource": LOKI,
         "expr": '{service_name=~"storefront|orders|payment|worker"} |~ "config change|demo control|nightly-report started"',
         "titleFormat": "Config change", "textFormat": "{{__line__}}"},
        {"name": "Deploys", "enable": True, "iconColor": "blue",
         "datasource": {"type": "grafana", "uid": "-- Grafana --"},
         "target": {"type": "tags", "tags": ["deploy"], "limit": 100, "matchAny": True}},
    ]},
    "templating": {"list": [{
        "name": "namespace", "label": "Environment", "type": "query", "datasource": PROM,
        "query": {"query": "label_values(traces_span_metrics_calls_total{service_namespace=\"shop\"}, k8s_namespace_name)", "refId": "ns"},
        "includeAll": True, "allValue": ".*", "multi": False, "refresh": 2,
        "current": {"text": "All", "value": "$__all"}}]},
    "panels": panels,
}

out = Path(__file__).resolve().parent.parent / "config/grafana/dashboards/observed-shop.json"
out.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n")
print(f"wrote {out} ({len(panels)} panels)")

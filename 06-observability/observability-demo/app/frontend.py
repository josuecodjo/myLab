"""Frontend / checkout service.

Deliberately "naive": when payment fails it only logs a generic error.
Its own logs will NOT tell you the root cause -- that's the point of the demo.
"""
import logging
import os

import requests
from flask import Flask, jsonify, request
from opentelemetry import trace

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logging.getLogger("werkzeug").setLevel(logging.WARNING)
log = logging.getLogger("frontend")

app = Flask(__name__)
PAYMENT_URL = os.getenv("PAYMENT_URL", "http://payment:8081")


@app.post("/checkout")
def checkout():
    order = request.get_json(force=True, silent=True) or {}
    currency = order.get("currency", "USD")
    amount = float(order.get("amount", 42.0))
    customer_id = order.get("customer_id", "anonymous")
    customer_tier = order.get("customer_tier", "standard")
    # High-cardinality, per-request context: cheap on a span, ruinous as a metric label.
    span = trace.get_current_span()
    span.set_attribute("order.currency", currency)
    span.set_attribute("customer.id", customer_id)
    span.set_attribute("customer.tier", customer_tier)

    try:
        r = requests.post(f"{PAYMENT_URL}/charge", json={"currency": currency, "amount": amount, "customer_id": customer_id}, timeout=3)
        r.raise_for_status()
    except requests.RequestException as e:
        log.error("checkout failed: payment service error: %s", e)
        return jsonify(status="failed"), 502

    log.info("checkout ok")
    return jsonify(status="ok", **r.json())


@app.get("/health")
def health():
    return "ok"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, threaded=True)

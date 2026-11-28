"""Payment service.

Simulated incident: a "config change" (toggled via /admin/fault) routes EUR
conversions to a slow legacy FX provider. Only EUR is affected, and only
part of the time -- the kind of thing dashboards average away.
"""
import logging
import random
import time

from flask import Flask, jsonify, request
from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logging.getLogger("werkzeug").setLevel(logging.WARNING)
log = logging.getLogger("payment")
tracer = trace.get_tracer("payment")

app = Flask(__name__)
FAULT = {"enabled": False}
FX_TIMEOUT_S = 2.0


def fx_provider(currency: str) -> str:
    if FAULT["enabled"] and currency == "EUR":
        return "fx-legacy.internal"  # the bad config
    return "fx-v2.internal"


def convert(currency: str, amount: float) -> float:
    provider = fx_provider(currency)
    # CLIENT span + peer.service: the FX provider is not instrumented, so this is
    # how it appears on the service map, as a "virtual node" with its own edge.
    with tracer.start_as_current_span("fx.convert", kind=SpanKind.CLIENT) as span:
        span.set_attribute("peer.service", provider)
        span.set_attribute("fx.currency", currency)
        span.set_attribute("fx.provider", provider)

        latency = random.uniform(0.8, 2.6) if provider == "fx-legacy.internal" else random.uniform(0.01, 0.05)
        if latency > FX_TIMEOUT_S:
            time.sleep(FX_TIMEOUT_S)
            err = TimeoutError(f"FX provider {provider} timed out after {int(FX_TIMEOUT_S * 1000)}ms")
            span.record_exception(err)
            span.set_status(Status(StatusCode.ERROR, str(err)))
            raise err
        time.sleep(latency)
        return round(amount * 1.0, 2)


@app.post("/charge")
def charge():
    body = request.get_json(force=True, silent=True) or {}
    currency = body.get("currency", "USD")
    amount = float(body.get("amount", 0))
    customer_id = body.get("customer_id", "anonymous")
    trace.get_current_span().set_attribute("customer.id", customer_id)

    try:
        usd = amount if currency == "USD" else convert(currency, amount)
    except TimeoutError as e:
        log.error("charge failed customer=%s currency=%s provider=%s reason=%s", customer_id, currency, fx_provider(currency), e)
        return jsonify(error=str(e)), 500

    with tracer.start_as_current_span("db.insert payment", kind=SpanKind.CLIENT) as span:
        span.set_attribute("db.system", "postgresql")
        time.sleep(random.uniform(0.005, 0.02))

    log.info("charge ok currency=%s amount_usd=%s", currency, usd)
    return jsonify(charged_usd=usd)


@app.post("/admin/fault")
def admin_fault():
    FAULT["enabled"] = request.args.get("enabled", "false").lower() == "true"
    log.warning("config change: fault enabled=%s", FAULT["enabled"])
    return jsonify(FAULT)


@app.get("/health")
def health():
    return "ok"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8081, threaded=True)

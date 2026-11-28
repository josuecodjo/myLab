"""Steady traffic: ~5 checkouts/s, mixed currencies, a pool of named customers."""
import os
import random
import time

import requests

URL = os.getenv("TARGET", "http://frontend:8080/checkout")
CURRENCIES = ["USD"] * 5 + ["CAD"] * 3 + ["EUR"] * 2
# 40 customers; the first 8 are "enterprise", so "who is affected?" has an answer
# that matters. Each customer pays in one currency, like a real billing account.
CUSTOMERS = [
    {"id": f"cust-{i:03d}", "tier": "enterprise" if i < 8 else "standard", "currency": random.Random(i).choice(CURRENCIES)}
    for i in range(40)
]

while True:
    try:
        c = random.choice(CUSTOMERS)
        requests.post(
            URL,
            json={"customer_id": c["id"], "customer_tier": c["tier"], "currency": c["currency"], "amount": round(random.uniform(5, 200), 2)},
            timeout=5,
        )
    except requests.RequestException:
        time.sleep(1)
    time.sleep(0.2)

import argparse
import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict

import httpx

# ---------------------------------------------------------------------------
# Zipf-like SKU selection (Reviewer 2: "SKU demand skew")
# ---------------------------------------------------------------------------
NUM_SKUS = 20
ZIPF_ALPHA = 1.2  # Shape parameter for Zipf distribution

def _zipf_weights(n: int, alpha: float) -> List[float]:
    raw = [1.0 / (k ** alpha) for k in range(1, n + 1)]
    total = sum(raw)
    return [w / total for w in raw]

ZIPF_WEIGHTS = _zipf_weights(NUM_SKUS, ZIPF_ALPHA)

def zipf_sku() -> str:
    """Return a SKU drawn from a Zipf distribution (SKU-1 most popular)."""
    r = random.random()
    cumulative = 0.0
    for i, w in enumerate(ZIPF_WEIGHTS):
        cumulative += w
        if r <= cumulative:
            return f"SKU-{i + 1}"
    return f"SKU-{NUM_SKUS}"


# Request type probabilities (mirrors 4-domain ERP workload)
# Orders: 50%, Inventory: 20%, Procurement: 15%, WarehouseEvents: 15%
REQUEST_MIX = [
    ("order", 0.50),
    ("inventory", 0.20),
    ("procurement", 0.15),
    ("warehouse_event", 0.15),
]

def pick_request_type() -> str:
    r = random.random()
    cumulative = 0.0
    for rtype, prob in REQUEST_MIX:
        cumulative += prob
        if r <= cumulative:
            return rtype
    return "order"


def run_load_test(base_url: str, pattern: str, tenant: str, vus: int, duration_s: int):
    print(f"Starting load test: {pattern}, {vus} VUs, {duration_s}s, {base_url}")

    start_time = time.time()
    end_time = start_time + duration_s

    # Setup headers
    headers = {"Content-Type": "application/json"}
    if pattern != "p1":
        headers["X-Tenant-ID"] = tenant
        headers["Tenant-ID"] = tenant
        headers["tenant-id"] = tenant
        headers["tenant_id"] = tenant
        headers["X_Tenant_ID"] = tenant

    # Setup - Replenish inventory for multiple SKUs
    try:
        with httpx.Client(timeout=10) as client:
            for i in range(1, NUM_SKUS + 1):
                if pattern in ["p1", "p2"]:
                    payload = {"sku": f"SKU-{i}", "on_hand": 5000, "reorder_point": 10}
                else:
                    payload = {"sku": f"SKU-{i}", "quantity": 5000, "reorder_point": 10}
                resp = client.post(f"{base_url}/inventory/replenish", json=payload, headers=headers)
                if resp.status_code not in [200, 201]:
                    print(f"  Setup SKU-{i} failed: {resp.status_code} {resp.text[:100]}")
    except Exception as e:
        print(f"Setup exception: {e}")

    def make_request(client: httpx.Client, req_type: str) -> tuple:
        """Execute one request of the given type. Returns (duration_ms, status_code)."""
        sku = zipf_sku()
        quantity = random.randint(1, 3)

        req_start = time.time()
        status = 0
        try:
            if req_type == "order":
                payload = {"sku": sku, "quantity": quantity}
                if pattern != "p1":
                    payload["tenant_id"] = tenant
                resp = client.post(f"{base_url}/orders", json=payload, headers=headers, timeout=5)

            elif req_type == "inventory":
                resp = client.get(f"{base_url}/inventory/summary", headers=headers, timeout=5)

            elif req_type == "procurement":
                payload = {"sku": sku, "quantity": quantity * 10}
                if pattern != "p1":
                    payload["tenant_id"] = tenant
                resp = client.post(f"{base_url}/procurement", json=payload, headers=headers, timeout=5)

            elif req_type == "warehouse_event":
                if pattern == "p1":
                    payload = {"event_type": "temperature", "payload": json.dumps({"temp_c": round(random.uniform(18, 30), 1)})}
                    resp = client.post(f"{base_url}/events/ingest", json=payload, headers=headers, timeout=5)
                else:
                    payload = {
                        "event_type": "temperature",
                        "payload": json.dumps({"temp_c": round(random.uniform(18, 30), 1)}),
                        "tenant_id": tenant,
                    }
                    endpoint = "/events/ingest" if pattern == "p2" else "/events"
                    resp = client.post(f"{base_url}{endpoint}", json=payload, headers=headers, timeout=5)
            else:
                return (0, 0)

            status = resp.status_code
        except Exception:
            status = 0

        duration = (time.time() - req_start) * 1000  # ms
        return (duration, status)

    def user_loop():
        local_results = []
        with httpx.Client() as client:
            while time.time() < end_time:
                req_type = pick_request_type()
                result = make_request(client, req_type)
                local_results.append(result)
                time.sleep(random.uniform(0.1, 0.5))  # Think time
        return local_results

    all_results = []
    with ThreadPoolExecutor(max_workers=vus) as executor:
        futures = [executor.submit(user_loop) for _ in range(vus)]
        for f in futures:
            all_results.extend(f.result())

    # Calculate metrics
    durations = [r[0] for r in all_results]
    successes = [r for r in all_results if r[1] == 200]
    errors = [r for r in all_results if r[1] != 200]

    durations.sort()
    count = len(durations)
    p50 = durations[int(count * 0.5)] if count > 0 else 0
    p95 = durations[int(count * 0.95)] if count > 0 else 0
    throughput = len(successes) / duration_s if duration_s > 0 else 0
    error_rate = len(errors) / count if count > 0 else 0

    metrics = {
        "p50_ms": round(p50, 3),
        "p95_ms": round(p95, 3),
        "throughput_rps": round(throughput, 3),
        "error_rate": round(error_rate, 6),
        "count": count
    }

    return metrics

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--pattern", required=True)
    parser.add_argument("--tenant", default="tenant-a")
    parser.add_argument("--vus", type=int, default=5)
    parser.add_argument("--duration", type=str, default="10s")
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    dur_s = int(args.duration.replace("s", "")) if args.duration.endswith("s") else int(args.duration)

    metrics = run_load_test(args.base_url, args.pattern, args.tenant, args.vus, dur_s)

    with open(args.output, "w") as f:
        json.dump(metrics, f)

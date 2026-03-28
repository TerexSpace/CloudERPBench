import subprocess
import sys
import time
import os
import socket
import csv
import json
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
P1_PORT = 8010
P2_PORT = 8020
P3_GATEWAY_PORT = 8030
P3_INVENTORY_PORT = 8031
P3_ORDERS_PORT = 8032
P3_PROCUREMENT_PORT = 8033
P3_WAREHOUSE_PORT = 8034
NATS_PORT = 4222
POSTGRES_PORT = 5433  # Host-mapped port for experiment Postgres

NUM_REPLICATIONS = 10  # Replications per (pattern, workload) cell

ROOT_DIR = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT_DIR / "infra" / "compose" / "docker-compose.yml"
RESULTS_DIR = ROOT_DIR / "results"
RESULTS_DIR.mkdir(exist_ok=True)

PYTHON_EXE = sys.executable

# App directories (avoids hyphenated Python module paths)
P1_APP_DIR = ROOT_DIR / "apps" / "p1-monolith"
P2_APP_DIR = ROOT_DIR / "apps" / "p2-modular-monolith"
P3_BASE_DIR = ROOT_DIR / "apps" / "p3-microservices"

# PostgreSQL connection string (matches docker-compose db service on host port 5433)
PG_URL = f"postgresql://erp:erp@localhost:{POSTGRES_PORT}/erp"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def is_port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("localhost", port)) == 0


def wait_for_port(port, timeout=30):
    start = time.time()
    while time.time() - start < timeout:
        if is_port_open(port):
            return True
        time.sleep(0.5)
    return False


def start_postgres():
    """Start the Postgres container from docker-compose (shared db service)."""
    print("Starting PostgreSQL via Docker Compose...")
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", "db"],
        cwd=str(COMPOSE_FILE.parent),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"  WARNING: Postgres docker-compose exit {result.returncode}: {result.stderr.strip()}")
    if not wait_for_port(POSTGRES_PORT, timeout=30):
        print("ERROR: PostgreSQL did not become ready on port", POSTGRES_PORT)
        sys.exit(1)
    time.sleep(2)
    print(f"  PostgreSQL ready on localhost:{POSTGRES_PORT}")


def start_nats():
    """Start the NATS container from docker-compose (profile p3)."""
    print("Starting NATS via Docker Compose...")
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "--profile", "p3", "up", "-d", "nats"],
        cwd=str(COMPOSE_FILE.parent),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"  WARNING: NATS docker-compose failed: {result.stderr.strip()}")
    if not wait_for_port(NATS_PORT, timeout=20):
        print("WARNING: NATS did not become ready on port", NATS_PORT)
        return False
    time.sleep(1)
    print(f"  NATS ready on localhost:{NATS_PORT}")
    return True


def stop_infra():
    """Stop all Docker Compose services."""
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "--profile", "p3", "down", "-v"],
        cwd=str(COMPOSE_FILE.parent),
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def reset_database():
    """Drop all tables in the public schema to ensure clean state between patterns."""
    try:
        import psycopg2
        conn = psycopg2.connect(PG_URL)
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute("""
            DO $$ DECLARE r RECORD;
            BEGIN
                FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname='public') LOOP
                    EXECUTE 'DROP TABLE IF EXISTS public.' || quote_ident(r.tablename) || ' CASCADE';
                END LOOP;
            END $$;
        """)
        cur.close()
        conn.close()
    except Exception as e:
        print(f"  Warning: Could not reset DB: {e}")


def start_process(cmd, env=None, cwd=None):
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    return subprocess.Popen(
        cmd,
        env=full_env,
        cwd=str(cwd or ROOT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_process(proc):
    if proc:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def run_loadgen(base_url, pattern, tenant, vus, duration, output_file):
    cmd = [
        PYTHON_EXE, str(ROOT_DIR / "scripts" / "pylab_loadgen.py"),
        "--base-url", base_url,
        "--pattern", pattern,
        "--tenant", tenant,
        "--vus", str(vus),
        "--duration", str(duration),
        "--output", str(output_file),
    ]
    result = subprocess.run(cmd, cwd=str(ROOT_DIR), capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ERROR: loadgen failed: {result.stderr[-500:] if result.stderr else 'no stderr'}")


# ---------------------------------------------------------------------------
# Pattern runners
# ---------------------------------------------------------------------------

def run_pattern_p1(workloads, rep, results):
    """Launch P1 monolith and run all workload tiers."""
    print(f"\n=== P1 Monolith (rep {rep + 1}/{NUM_REPLICATIONS}) ===")
    reset_database()
    proc = start_process(
        [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--port", str(P1_PORT)],
        env={"DATABASE_URL": PG_URL},
        cwd=P1_APP_DIR,
    )
    try:
        if not wait_for_port(P1_PORT):
            print("  Failed to start P1")
            return
        for wl in workloads:
            tag = f"p1_{wl['name']}_rep{rep + 1}"
            out_file = RESULTS_DIR / f"manual_{tag}.json"
            print(f"  {wl['name']} ({wl['vus']} VUs, {wl['duration']}s)...")
            try:
                run_loadgen(f"http://localhost:{P1_PORT}", "p1", "tenant-a",
                            wl["vus"], wl["duration"], out_file)
                with open(out_file) as f:
                    data = json.load(f)
                results.append({"pattern": "p1", "workload": wl["name"], **data})
            except Exception as e:
                print(f"    Failed: {e}")
    finally:
        stop_process(proc)


def run_pattern_p2(workloads, rep, results):
    """Launch P2 modular monolith and run all workload tiers."""
    print(f"\n=== P2 Modular Monolith (rep {rep + 1}/{NUM_REPLICATIONS}) ===")
    reset_database()
    proc = start_process(
        [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--port", str(P2_PORT)],
        env={"DATABASE_URL": PG_URL},
        cwd=P2_APP_DIR,
    )
    try:
        if not wait_for_port(P2_PORT):
            print("  Failed to start P2")
            return
        for wl in workloads:
            tag = f"p2_{wl['name']}_rep{rep + 1}"
            out_file = RESULTS_DIR / f"manual_{tag}.json"
            print(f"  {wl['name']} ({wl['vus']} VUs, {wl['duration']}s)...")
            try:
                run_loadgen(f"http://localhost:{P2_PORT}", "p2", "tenant-a",
                            wl["vus"], wl["duration"], out_file)
                with open(out_file) as f:
                    data = json.load(f)
                results.append({"pattern": "p2", "workload": wl["name"], **data})
            except Exception as e:
                print(f"    Failed: {e}")
    finally:
        stop_process(proc)


def run_pattern_p3(workloads, rep, results, nats_ok):
    """Launch P3 microservices (5 containers) and run all workload tiers."""
    print(f"\n=== P3 Microservices (rep {rep + 1}/{NUM_REPLICATIONS}) ===")
    if not nats_ok and not is_port_open(NATS_PORT):
        print("  Skipping P3 (NATS not available)")
        return

    reset_database()
    # PYTHONPATH must include P3 base so `from common.db import ...` resolves
    p3_env = {
        "NATS_URL": f"nats://localhost:{NATS_PORT}",
        "DATABASE_URL": PG_URL,
        "PYTHONPATH": str(P3_BASE_DIR),
    }

    procs = []
    p3_services = [
        ("inventory",        P3_INVENTORY_PORT,   "inventory"),
        ("orders",           P3_ORDERS_PORT,      "orders"),
        ("procurement",      P3_PROCUREMENT_PORT, "procurement"),
        ("warehouse-events", P3_WAREHOUSE_PORT,   "warehouse-events"),
    ]
    try:
        for svc_dir, port, _name in p3_services:
            procs.append(start_process(
                [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                env=p3_env,
                cwd=P3_BASE_DIR / svc_dir,
            ))

        # API gateway (no common/ imports needed, but set PYTHONPATH anyway)
        gw_env = {
            **p3_env,
            "ORDERS_URL": f"http://localhost:{P3_ORDERS_PORT}",
            "INVENTORY_URL": f"http://localhost:{P3_INVENTORY_PORT}",
            "PROCUREMENT_URL": f"http://localhost:{P3_PROCUREMENT_PORT}",
            "WAREHOUSE_EVENTS_URL": f"http://localhost:{P3_WAREHOUSE_PORT}",
        }
        procs.append(start_process(
            [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--port", str(P3_GATEWAY_PORT)],
            env=gw_env,
            cwd=P3_BASE_DIR / "api-gateway",
        ))

        # Wait for all services
        all_up = True
        for svc_dir, port, name in p3_services:
            if not wait_for_port(port, timeout=15):
                print(f"  WARNING: {name} did not start on port {port}")
                all_up = False
        if not wait_for_port(P3_GATEWAY_PORT, timeout=15):
            print("  Failed to start P3 Gateway")
            return

        for wl in workloads:
            tag = f"p3_{wl['name']}_rep{rep + 1}"
            out_file = RESULTS_DIR / f"manual_{tag}.json"
            print(f"  {wl['name']} ({wl['vus']} VUs, {wl['duration']}s)...")
            try:
                run_loadgen(f"http://localhost:{P3_GATEWAY_PORT}", "p3", "tenant-a",
                            wl["vus"], wl["duration"], out_file)
                with open(out_file) as f:
                    data = json.load(f)
                results.append({"pattern": "p3", "workload": wl["name"], **data})
            except Exception as e:
                print(f"    Failed: {e}")
    finally:
        for p in procs:
            stop_process(p)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print("=" * 60)
    print("CloudERPBench Manual Runner")
    print(f"  Database: PostgreSQL (Docker Compose, port {POSTGRES_PORT})")
    print(f"  Replications: {NUM_REPLICATIONS}")
    print("=" * 60)

    start_postgres()
    nats_ok = start_nats()

    workloads = [
        {"name": "low",    "vus": 5,  "duration": 30},
        {"name": "medium", "vus": 15, "duration": 60},
        {"name": "high",   "vus": 40, "duration": 90},
    ]

    results = []

    try:
        for rep in range(NUM_REPLICATIONS):
            print(f"\n{'-' * 60}")
            print(f"  REPLICATION {rep + 1} / {NUM_REPLICATIONS}")
            print(f"{'-' * 60}")
            run_pattern_p1(workloads, rep, results)
            run_pattern_p2(workloads, rep, results)
            run_pattern_p3(workloads, rep, results, nats_ok)
    finally:
        stop_infra()

    # Write CSV
    csv_path = RESULTS_DIR / "manual_results.csv"
    fieldnames = ["pattern", "workload", "p50_ms", "p95_ms",
                  "throughput_rps", "error_rate", "count"]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow({k: r.get(k, "") for k in fieldnames})

    print(f"\n{'=' * 60}")
    print(f"Done. {len(results)} rows written to {csv_path}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()

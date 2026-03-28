import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "infra" / "compose" / "docker-compose.yml"
RESULTS_DIR = ROOT / "results"


def run(cmd, cwd=None):
    result = subprocess.run(cmd, cwd=cwd, check=False)
    if result.returncode != 0:
        print(f"Command failed: {' '.join(cmd)}", file=sys.stderr)
        sys.exit(result.returncode)


def parse_duration(duration: str) -> float:
    if duration.endswith("s"):
        return float(duration[:-1])
    if duration.endswith("m"):
        return float(duration[:-1]) * 60
    return float(duration)


def collect_from_summary(path: Path, duration_s: float):
    with path.open() as f:
        data = json.load(f)
    metrics = data.get("metrics", {})
    duration = metrics.get("http_req_duration", {}).get("values", {})
    errors = metrics.get("http_req_failed", {}).get("values", {})
    http_reqs = metrics.get("http_reqs", {}).get("values", {})

    p50 = duration.get("p(50)", 0)
    p95 = duration.get("p(95)", 0)
    throughput = 0
    count = http_reqs.get("count")
    if count is not None and duration_s > 0:
        throughput = count / duration_s
    error_rate = errors.get("rate", 0)
    return p50, p95, throughput, error_rate


def run_workload(pattern_id, base_url, workload, tenant, replication):
    RESULTS_DIR.mkdir(exist_ok=True)
    duration_s = parse_duration(workload["duration"])
    summary_path = RESULTS_DIR / f"summary-{pattern_id}-{workload['name']}-rep{replication}.json"
    stages = json.dumps(
        [
            {"duration": workload["duration"], "target": workload["vus"]},
            {"duration": "5s", "target": 0},
        ],
        separators=(",", ":"),
    )

    env_args = [
        "-e",
        f"LOADGEN_BASE_URL={base_url}",
        "-e",
        f"LOADGEN_PATTERN={pattern_id}",
        "-e",
        f"LOADGEN_TENANT={tenant}",
        "-e",
        f"STAGES={stages}",
        "-e",
        "PAUSE=0.2",
    ]
    volume = f"{RESULTS_DIR}:/results"
    cmd = [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "--profile",
        pattern_id,
        "--profile",
        "load",
        "run",
        "--rm",
        *env_args,
        "-v",
        volume,
        "loadgen",
        "run",
        "--summary-export",
        f"/results/{summary_path.name}",
        "/workload.js",
    ]
    run(cmd, cwd=COMPOSE_FILE.parent)
    return collect_from_summary(summary_path, duration_s)


def start_stack(profile):
    cmd = [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "--profile",
        profile,
        "up",
        "-d",
    ]
    run(cmd, cwd=COMPOSE_FILE.parent)
    time.sleep(5)


def stop_stack(profile):
    cmd = [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "--profile",
        profile,
        "down",
        "-v",
    ]
    run(cmd, cwd=COMPOSE_FILE.parent)


def main():
    parser = argparse.ArgumentParser(description="Run CloudERPBench experiment matrix")
    parser.add_argument(
        "--matrix",
        default=str(ROOT / "experiments" / "matrix.yaml"),
        help="Path to experiment matrix YAML",
    )
    args = parser.parse_args()

    with open(args.matrix) as f:
        matrix = yaml.safe_load(f)

    workloads = []
    for name, cfg in matrix["workloads"].items():
        cfg["name"] = name
        workloads.append(cfg)

    patterns = matrix["patterns"]
    tenant = matrix.get("tenant", "tenant-a")
    replications = matrix.get("replications", 3)

    results_rows = []
    for pattern in patterns:
        pattern_id = pattern["id"]
        base_url = pattern["base_url"]
        profile = pattern_id

        start_stack(profile)
        for workload in workloads:
            for rep in range(1, replications + 1):
                metrics = run_workload(pattern_id, base_url, workload, tenant, rep)
                results_rows.append(
                    {
                        "pattern": pattern["name"],
                        "workload": workload["name"],
                        "replication": rep,
                        "p50_ms": metrics[0],
                        "p95_ms": metrics[1],
                        "throughput_rps": metrics[2],
                        "error_rate": metrics[3],
                    }
                )
        stop_stack(profile)

    results_path = RESULTS_DIR / "results.csv"
    with results_path.open("w") as f:
        f.write("pattern,workload,replication,p50_ms,p95_ms,throughput_rps,error_rate\n")
        for row in results_rows:
            f.write(
                f"{row['pattern']},{row['workload']},{row['replication']},{row['p50_ms']},{row['p95_ms']},{row['throughput_rps']},{row['error_rate']}\n"
            )

    print(f"Wrote {results_path}")


if __name__ == "__main__":
    main()

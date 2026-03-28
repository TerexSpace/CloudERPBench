# CloudERPBench

Open-source benchmarking testbed for evaluating cloud ERP deployment patterns (monolith vs modular monolith vs microservices with event bus) for SME-scale workloads. All experiments run from Docker Compose; Kubernetes manifests are provided as a starting point.

## Repo Layout
- `apps/` — services for three patterns (P1 monolith, P2 modular monolith multi-tenant, P3 microservices + NATS).
- `loadgen/` — k6 workload definitions and Dockerfile.
- `infra/compose/` — Docker Compose stack + env template; `infra/k8s/` optional manifests.
- `observability/` — Prometheus, Grafana, and OTEL collector config.
- `experiments/` — matrix definitions, cost assumptions.
- `analysis/` — scripts to build plots/tables from experiment outputs.
- `paper-assets/` — generated figures/tables for the manuscript.
- `scripts/` — automation (`run_all.sh`, experiment runner).
- `tests/` — unit tests for business logic.

## Quickstart (Docker Compose)
1. `cp infra/compose/.env.example infra/compose/.env`
2. Install Python deps for the helper scripts (one-time): `pip install -r requirements-dev.txt`
3. Build the images you need:
   ```bash
   docker compose -f infra/compose/docker-compose.yml --profile p1 build  # repeat for --profile p2 / p3 as needed
   ```
4. Run one stack + short load (example: P1 monolith):
   ```bash
   docker compose -f infra/compose/docker-compose.yml --profile p1 up -d db p1-monolith
   docker compose -f infra/compose/docker-compose.yml run --rm \
     -e LOADGEN_PATTERN=p1 \
     -e LOADGEN_BASE_URL=http://p1-monolith:8000 \
     -e STAGES='[{"duration":"5s","target":2},{"duration":"5s","target":0}]' \
     -e PAUSE=0.1 \
     loadgen run /workload.js
   docker compose -f infra/compose/docker-compose.yml --profile p1 down
   ```
5. Full experiment matrix + plots:
   ```bash
   ./scripts/run_all.sh
   ```
   Outputs: `results/results.csv`, `results/results_with_costs.csv`, `paper-assets/latency_curves.png`, `paper-assets/cost_frontier.png`.

## Patterns Implemented
- **P1:** Monolith + single-tenant FastAPI service + Postgres.
- **P2:** Modular monolith + multi-tenant (header-driven `X-Tenant-ID`) sharing one Postgres schema.
- **P3:** Microservices (orders, inventory, procurement, warehouse-events) + API gateway + NATS event bus.

## Workloads
- k6 script (`loadgen/workload.js`) supports P1/P2/P3 via env vars: `PATTERN`, `BASE_URL`, `TENANT`, optional `STAGES` JSON, and `PAUSE` seconds.
- Experiment matrix: `experiments/matrix.yaml` (workload tiers, replications, seed, tenant).

## Observability
- Prometheus scrape config and Grafana provisioning are under `observability/`.
- Enable with Compose profile `obs`: `docker compose -f infra/compose/docker-compose.yml --profile obs up -d`.

## Kubernetes (optional)
- Example manifest for P1 at `infra/k8s/p1-monolith.yaml`. Adjust image names (`clouderpbench/*`) when pushing to your registry.

## CI
- GitHub Actions workflow runs lint/tests and a tiny Compose smoke test (`.github/workflows/ci.yml`).

## License
MIT License. See `LICENSE`.

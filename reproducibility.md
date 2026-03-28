# Reproducibility Notes

## Environment
- OS: Linux, macOS, or Windows with Docker Desktop installed and running
- Docker Engine: >= 24.0 with Compose plugin >= 2.20 (Docker Desktop includes both)
- Minimum hardware: 4 vCPU, 8 GB RAM, 15 GB free disk (for images + metrics)
- Python: >= 3.8 for analysis scripts
- Optional: Kubernetes cluster (kind/minikube) for manifests in `infra/k8s/`

## Seeds and Determinism
- Experiment matrix seed: `experiments/matrix.yaml` (`seed: 42`, `replications: 3`)
- Load generator randomness: k6 uses `__ENV.SEED`; set `K6_SEED` to override per run.
- Cost assumptions: `experiments/cost_assumptions.yaml` (edit to reflect actual pricing).

## How to Reproduce
1. Copy `.env.example` to `.env` inside `infra/compose/` and adjust credentials if needed.
2. Build once: `docker compose -f infra/compose/docker-compose.yml --profile p1 build` (repeats for p2/p3 if desired).
3. Run all experiments and plots from a clean checkout:
   ```bash
   ./scripts/run_all.sh
   ```
4. Outputs are written to:
   - `results/results.csv` and `results/results_with_costs.csv`
   - `paper-assets/latency_curves.png` and `paper-assets/cost_frontier.png`

## Notes
- If GPU drivers are present, they are unused; workloads are CPU-bound HTTP traffic.
- Network access is only required to pull container images during the first run.
- Tests use SQLite; production services run against Postgres in Docker.

## Generating Paper Results
To reproduce the experimental results for the paper:
1. Ensure Docker Desktop is running with at least 8GB RAM allocated
2. Install Python dependencies: `pip install -r requirements-dev.txt`
3. Run full experiment matrix: `./scripts/run_all.sh`
4. Results will be generated in `results/` and `paper-assets/` directories
5. Update LaTeX with actual results before submission

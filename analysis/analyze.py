from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml
from scipy import stats

matplotlib.use("Agg")


ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results" / "manual_results.csv"
PAPER_ASSETS = ROOT / "paper-assets"
PAPER_ASSETS.mkdir(exist_ok=True)

# Map short pattern ids used in CSV to canonical names in cost_assumptions.yaml
PATTERN_NAME_MAP = {
    "p1": "monolith-single-tenant",
    "p2": "modular-monolith-multi-tenant",
    "p3": "microservices-event-bus",
}


def load_costs():
    cost_file = ROOT / "experiments" / "cost_assumptions.yaml"
    if cost_file.exists():
        with cost_file.open() as f:
            return yaml.safe_load(f).get("hourly_usd", {})
    return {}


def attach_costs(df: pd.DataFrame, cost_map: dict) -> pd.DataFrame:
    """Attach hourly cost and cost-per-1000-txn using the canonical name mapping."""
    df = df.copy()
    df["hourly_cost_usd"] = df["pattern"].map(
        lambda p: cost_map.get(PATTERN_NAME_MAP.get(p, p), 0.0)
    )
    df["monthly_cost_usd"] = df["hourly_cost_usd"] * 730  # ~730 hrs/month
    df["cost_per_1000_txn"] = df.apply(
        lambda row: (
            (row.hourly_cost_usd / (row.throughput_rps * 3600 / 1000))
            if row.throughput_rps > 0
            else float("nan")
        ),
        axis=1,
    )
    return df


def aggregate(df: pd.DataFrame) -> pd.DataFrame:
    grouped = (
        df.groupby(["pattern", "workload"], as_index=False)
        .agg(
            {
                "p50_ms": "median",
                "p95_ms": "median",
                "throughput_rps": "mean",
                "error_rate": "mean",
            }
        )
    )
    return grouped


# ---------------------------------------------------------------------------
# Statistical analysis helpers (Reviewer 2: "formal definitions")
# ---------------------------------------------------------------------------

def cliffs_delta(x, y):
    """Compute Cliff's delta effect size between two samples."""
    n_x, n_y = len(x), len(y)
    if n_x == 0 or n_y == 0:
        return float("nan")
    more = sum(1 for xi in x for yi in y if xi > yi)
    less = sum(1 for xi in x for yi in y if xi < yi)
    return (more - less) / (n_x * n_y)


def cliffs_delta_category(d):
    """Classify effect size: negligible / small / medium / large."""
    d_abs = abs(d)
    if d_abs < 0.147:
        return "negligible"
    if d_abs < 0.33:
        return "small"
    if d_abs < 0.474:
        return "medium"
    return "large"


def bootstrap_ci(data, stat_fn=np.median, n_boot=1000, ci=0.95, seed=42):
    """Bootstrap confidence interval for a statistic."""
    rng = np.random.RandomState(seed)
    boot_stats = [stat_fn(rng.choice(data, size=len(data), replace=True)) for _ in range(n_boot)]
    alpha = (1 - ci) / 2
    return np.quantile(boot_stats, alpha), np.quantile(boot_stats, 1 - alpha)


def pairwise_statistical_tests(df_raw: pd.DataFrame) -> pd.DataFrame:
    """Perform Mann-Whitney U and Cliff's delta between all pattern pairs per workload."""
    patterns = sorted(df_raw["pattern"].unique())
    workloads = sorted(df_raw["workload"].unique())
    rows = []
    for wl in workloads:
        for i, pa in enumerate(patterns):
            for pb in patterns[i + 1:]:
                a = df_raw.loc[(df_raw["pattern"] == pa) & (df_raw["workload"] == wl), "p95_ms"].values
                b = df_raw.loc[(df_raw["pattern"] == pb) & (df_raw["workload"] == wl), "p95_ms"].values
                if len(a) < 2 or len(b) < 2:
                    continue
                u_stat, p_val = stats.mannwhitneyu(a, b, alternative="two-sided")
                cd = cliffs_delta(a, b)
                rows.append({
                    "workload": wl,
                    "pair": f"{pa} vs {pb}",
                    "U_statistic": u_stat,
                    "p_value": round(p_val, 6),
                    "cliffs_delta": round(cd, 4),
                    "effect_size": cliffs_delta_category(cd),
                })
    return pd.DataFrame(rows)


def compute_bootstrap_cis(df_raw: pd.DataFrame) -> pd.DataFrame:
    """Compute 95% bootstrap CIs for median p95 latency per pattern x workload."""
    rows = []
    for (pat, wl), grp in df_raw.groupby(["pattern", "workload"]):
        vals = grp["p95_ms"].values
        if len(vals) < 2:
            lo, hi = vals[0] if len(vals) else float("nan"), vals[0] if len(vals) else float("nan")
        else:
            lo, hi = bootstrap_ci(vals)
        rows.append({
            "pattern": pat,
            "workload": wl,
            "median_p95_ms": round(float(np.median(vals)), 2),
            "ci_lower": round(float(lo), 2),
            "ci_upper": round(float(hi), 2),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_latency(df: pd.DataFrame):
    workload_order = ["low", "medium", "high"]
    df = df.copy()
    df["workload_order"] = df["workload"].apply(
        lambda w: workload_order.index(w) if w in workload_order else len(workload_order)
    )
    fig, ax = plt.subplots(figsize=(8, 5))
    for pattern, group in df.groupby("pattern"):
        sorted_group = group.sort_values("workload_order")
        ax.plot(sorted_group["workload"], sorted_group["p95_ms"], marker="o", label=pattern)
    ax.set_ylabel("p95 latency (ms)")
    ax.set_xlabel("Workload tier")
    ax.set_title("P95 Latency vs. Workload Intensity by Pattern")
    ax.legend()
    fig.tight_layout()
    out_path = PAPER_ASSETS / "latency_curves.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    return out_path


def plot_cost_frontier(df: pd.DataFrame):
    fig, ax = plt.subplots(figsize=(8, 5))
    for pattern, group in df.groupby("pattern"):
        valid = group.dropna(subset=["cost_per_1000_txn"])
        if valid.empty:
            continue
        ax.scatter(
            valid["throughput_rps"],
            valid["cost_per_1000_txn"],
            label=pattern,
            s=80,
        )
    ax.set_xlabel("Throughput (req/s)")
    ax.set_ylabel("Cost per 1,000 transactions (USD)")
    ax.set_title("Cost--Performance Frontier (lower-right is better)")
    ax.legend()
    fig.tight_layout()
    out_path = PAPER_ASSETS / "cost_frontier.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    return out_path


def plot_error_rates(df: pd.DataFrame):
    workload_order = ["low", "medium", "high"]
    df = df.copy()
    df["workload_order"] = df["workload"].apply(
        lambda w: workload_order.index(w) if w in workload_order else len(workload_order)
    )
    fig, ax = plt.subplots(figsize=(8, 5))
    for pattern, group in df.groupby("pattern"):
        sorted_group = group.sort_values("workload_order")
        ax.bar(
            [f"{wl}\n({pattern})" for wl in sorted_group["workload"]],
            sorted_group["error_rate"] * 100,
            label=pattern,
        )
    ax.set_ylabel("Error rate (%)")
    ax.set_xlabel("Workload tier / Pattern")
    ax.set_title("Error Rate by Pattern and Workload")
    ax.legend()
    fig.tight_layout()
    out_path = PAPER_ASSETS / "error_rates.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    return out_path


def main():
    if not RESULTS.exists():
        raise SystemExit(f"results file missing: {RESULTS}")

    df_raw = pd.read_csv(RESULTS)
    df = aggregate(df_raw)
    costs = load_costs()
    df = attach_costs(df, costs)

    # Plots
    latency_path = plot_latency(df)
    cost_path = plot_cost_frontier(df)
    error_path = plot_error_rates(df)

    # Statistical analysis
    stat_tests = pairwise_statistical_tests(df_raw)
    stat_path = RESULTS.parent / "statistical_tests.csv"
    stat_tests.to_csv(stat_path, index=False)

    ci_df = compute_bootstrap_cis(df_raw)
    ci_path = RESULTS.parent / "bootstrap_cis.csv"
    ci_df.to_csv(ci_path, index=False)

    # Enriched results
    enriched_path = RESULTS.parent / "results_with_costs.csv"
    df.to_csv(enriched_path, index=False)

    print(f"Wrote {latency_path}")
    print(f"Wrote {cost_path}")
    print(f"Wrote {error_path}")
    print(f"Wrote {stat_path}")
    print(f"Wrote {ci_path}")
    print(f"Wrote {enriched_path}")

    # Print summary tables for paper
    print("\n--- Cost-Performance Summary ---")
    print(df[["pattern", "workload", "p95_ms", "throughput_rps", "error_rate",
              "monthly_cost_usd", "cost_per_1000_txn"]].to_string(index=False))

    if not stat_tests.empty:
        print("\n--- Statistical Tests ---")
        print(stat_tests.to_string(index=False))

    if not ci_df.empty:
        print("\n--- Bootstrap 95% CIs (p95 latency) ---")
        print(ci_df.to_string(index=False))


if __name__ == "__main__":
    main()

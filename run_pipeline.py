"""Day 1 pipeline: raw CSV -> cleaned data -> enrichment -> metrics -> SQLite -> charts.

Run from the repo root:
    python run_pipeline.py
    python run_pipeline.py --raw data/raw/fraudTrain.csv --out data/processed
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from analytics import charts, spending_metrics as sm
from analytics.customer_profiling import build_customer_profiles
from analytics.enrichment import build_customers, inject_defects, save_log
from analytics.transaction_cleaning import clean_transactions, resolve_transactions
from analytics.validation import check_resolution_against_log
from database import db

ROOT = Path(__file__).resolve().parent


def main(raw_path: Path, out_dir: Path, figures_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load and clean the raw file.
    raw = pd.read_csv(raw_path)
    print("Input shape :", raw.shape)
    clean = clean_transactions(raw)
    print("Cleaned shape:", clean.shape)
    clean.to_parquet(out_dir / "transactions_cleaned.parquet", index=False)

    # 2. Enrich: customers table, then planted defects with a ground-truth log.
    customers = build_customers(clean)
    dirty, log = inject_defects(clean)
    save_log(log, out_dir / "injection_log.json")
    print("With defects :", dirty.shape)

    # 3. Resolve defects, then PROVE it worked by checking against the log.
    tx = resolve_transactions(dirty)
    checks = check_resolution_against_log(dirty, tx, log)
    for name, ok in checks.items():
        print(f"  [{'ok' if ok else 'FAIL'}] {name}")
    assert all(checks.values()), "Resolution does not match the injection log"

    # 4. Metrics (pandas).
    monthly = sm.monthly_spend(tx)
    share = sm.category_share(tx)
    metrics = {
        "monthly_spend": monthly,
        "category_share": share,
        "merchant_concentration": sm.merchant_concentration(tx),
        "top_merchants": sm.top_merchants(tx),
        "customer_spend_deciles": sm.customer_spend_deciles(tx),
        "spend_by_weekday_hour": sm.spend_by_weekday_hour(tx),
        "rfm": sm.recency_frequency_monetary(tx),
        "utilisation": sm.utilisation_proxy(tx, customers),
        "distance_summary": sm.distance_summary(tx),
    }
    metrics_dir = out_dir / "metrics"
    metrics_dir.mkdir(exist_ok=True)
    for name, df in metrics.items():
        df.to_csv(metrics_dir / f"{name}.csv", index=False)
    sm.ticket_size_stats(tx).rename("value").to_csv(metrics_dir / "ticket_size_stats.csv", index_label="metric")
    sm.data_quality_rates(dirty).rename("value").to_csv(metrics_dir / "data_quality_rates.csv", index_label="metric")

    # 5. Customer profiles.
    profiles = build_customer_profiles(tx, customers)
    profiles.to_parquet(out_dir / "customer_profiles.parquet", index=False)

    # 6. SQLite.
    conn = db.connect(out_dir / "cardwise.db")
    db.write_tables(
        conn,
        {
            "transactions": tx,
            "customers": customers,
            "customer_profiles": profiles,
            "metric_monthly_spend": monthly,
            "metric_category_share": share,
        },
    )
    conn.close()

    # 7. Charts.
    charts.plot_spend_vs_txn_share(share, figures_dir / "spend_vs_txn_share.png")
    charts.plot_monthly_trend(monthly, figures_dir / "monthly_trend.png")
    charts.plot_ticket_distribution(tx, figures_dir / "ticket_distribution.png")
    charts.plot_weekday_hour_heatmap(metrics["spend_by_weekday_hour"], figures_dir / "weekday_hour_heatmap.png")

    print("Customers    :", len(customers), "| profiles:", profiles.shape)
    print("Done. Outputs in", out_dir, "and", figures_dir)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", type=Path, default=ROOT / "data/raw/fraudTrain.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "data/processed")
    parser.add_argument("--figures", type=Path, default=ROOT / "reports/figures")
    args = parser.parse_args()
    main(args.raw, args.out, args.figures)
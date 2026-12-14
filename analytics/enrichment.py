"""Synthetic enrichment for the Sparkov data.

Sparkov has no credit limits, billing cycles, consent flags, refunds, reversals
or subscriptions, yet a credit-card analysis needs all of them. This module
creates them, reproducibly, from a seed.

Reproducibility rule: every function builds ONE `np.random.default_rng(seed)`
and draws from it in a fixed order. Change the order and the output changes,
so do not reorder the draws casually.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from analytics.transaction_cleaning import add_category_fields

# ---- customers table --------------------------------------------------------
CARD_PRODUCTS = ["Classic", "Rewards", "Premium"]
CARD_WEIGHTS = [0.60, 0.30, 0.10]
# Limit = a multiple of the customer's own busy-month spend. Better cards get
# more headroom, as a real underwriter would give them.
LIMIT_FACTOR_RANGE = {"Classic": (1.5, 2.5), "Rewards": (2.0, 3.5), "Premium": (3.0, 5.0)}
PEAK_HEADROOM = 1.2      # limit is never below 120% of the customer's biggest month
LIMIT_ROUND_TO = 1_000   # real limits are round numbers
MIN_LIMIT = 2_000
CONSENT_RATE = 0.70
DND_RATE = 0.10


def build_customers(clean: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """One row per customer: card product, credit limit, cycle day, consent, DND.

    Why derive the limit from spend instead of drawing it at random?
    A random limit would put some customers far over their limit, so the
    utilisation metric would be nonsense. Anchoring on the customer's own
    spend keeps utilisation believable while the factor adds variety.

    Fraud rows are excluded from the spend that drives the limit, because
    disputed spend should not make a customer look richer.
    """
    ids = np.sort(clean["customer_id"].unique())
    real = clean.loc[clean["is_fraud"] == 0]
    month = real["txn_ts"].dt.strftime("%Y-%m")
    monthly = real.groupby(["customer_id", month])["amount"].sum()
    per_customer = monthly.groupby(level="customer_id")
    p90 = per_customer.quantile(0.9).reindex(ids).fillna(0.0).to_numpy()
    peak = per_customer.max().reindex(ids).fillna(0.0).to_numpy()

    rng = np.random.default_rng(seed)
    n = len(ids)
    product = rng.choice(CARD_PRODUCTS, size=n, p=CARD_WEIGHTS)
    low = np.array([LIMIT_FACTOR_RANGE[p][0] for p in product])
    high = np.array([LIMIT_FACTOR_RANGE[p][1] for p in product])
    factor = rng.uniform(low, high)
    raw_limit = np.maximum.reduce([p90 * factor, peak * PEAK_HEADROOM, np.full(n, MIN_LIMIT)])
    credit_limit = (np.ceil(raw_limit / LIMIT_ROUND_TO) * LIMIT_ROUND_TO).astype(int)
    cycle_day = rng.integers(1, 29, size=n)          # 1..28 so every month has it
    marketing_consent = rng.random(n) < CONSENT_RATE
    dnd_flag = rng.random(n) < DND_RATE               # independent of consent on purpose

    return pd.DataFrame(
        {
            "customer_id": ids,
            "card_product": product,
            "credit_limit": credit_limit,
            "cycle_day": cycle_day,
            "marketing_consent": marketing_consent,
            "dnd_flag": dnd_flag,
        }
    )


# ---- defect injection -------------------------------------------------------
SUBSCRIPTIONS = [
    {"merchant": "StreamFlix", "category": "entertainment", "amount": 15.99},
    {"merchant": "FitClub Gym", "category": "health_fitness", "amount": 39.00},
    {"merchant": "CloudStore", "category": "misc_net", "amount": 9.99},
]


def _subscription_rows(clean, rng, customers_per_merchant):
    """Monthly same-amount charges for a random subset of customers."""
    ids = np.sort(clean["customer_id"].unique())
    first, last = clean["txn_ts"].min(), clean["txn_ts"].max()
    months = pd.period_range(first.to_period("M"), last.to_period("M"), freq="M")
    rows, recurring = [], {}
    for sub in SUBSCRIPTIONS:
        chosen = rng.choice(ids, size=min(customers_per_merchant, len(ids)), replace=False)
        recurring[sub["merchant"]] = sorted(chosen.tolist())
        slug = sub["merchant"].replace(" ", "").lower()
        for cust in chosen:
            day = int(rng.integers(1, 29))
            for period in months:
                ts = period.start_time + pd.Timedelta(days=day - 1, hours=3)
                if first <= ts <= last:
                    rows.append(
                        {
                            "txn_id": f"sub-{slug}-{cust}-{period}",
                            "customer_id": cust,
                            "txn_ts": ts,
                            "merchant_clean": sub["merchant"],
                            "category": sub["category"],
                            "amount": sub["amount"],
                        }
                    )
    subs = pd.DataFrame(rows)
    subs = add_category_fields(subs)  # reuse the same channel / group rules
    attrs = clean.drop_duplicates("customer_id")[
        ["customer_id", "gender", "city", "state", "city_pop", "job", "age_band"]
    ]
    subs = subs.merge(attrs, on="customer_id", how="left")
    subs["distance_km"] = np.nan  # online charge: no meaningful distance
    subs["is_fraud"] = 0
    return subs, recurring


def inject_defects(
    clean: pd.DataFrame,
    seed: int = 7,
    dup_rate: float = 0.005,
    n_refunds: int = 200,
    n_reversals: int = 100,
    customers_per_subscription: int = 40,
) -> tuple[pd.DataFrame, dict]:
    """Add realistic defects and return (dirty_table, ground_truth_log).

    Why inject? Sparkov is perfectly clean, so cleaning code would never be
    exercised. By planting known defects and logging exactly what was planted,
    we can PROVE the cleaning rules work (see analytics/validation.py).
    """
    rng = np.random.default_rng(seed)
    base = clean.assign(txn_type="purchase", status="settled", original_txn_id=None)

    # Refunds and reversals must come from different, non-fraud purchases.
    pool = base.index[base["is_fraud"] == 0].to_numpy()
    picks = rng.choice(pool, size=n_refunds + n_reversals, replace=False)
    refund_idx, reversal_idx = picks[:n_refunds], picks[n_refunds:]

    # Reversal = authorisation cancelled: same row, status flipped, no new row.
    base.loc[reversal_idx, "status"] = "reversed"

    # Refund = NEW negative row, 1-14 days later, pointing back at the original.
    refunds = base.loc[refund_idx].copy()
    refunds["original_txn_id"] = refunds["txn_id"]
    refunds["txn_id"] = "refund-" + refunds["txn_id"]
    refunds["txn_type"] = "refund"
    refunds["amount"] = -refunds["amount"]
    delay = pd.to_timedelta(rng.integers(1, 15, size=len(refunds)), unit="D")
    refunds["txn_ts"] = (refunds["txn_ts"] + delay).clip(upper=base["txn_ts"].max())

    # Duplicates = exact copies (same txn_id): a double-posted transaction.
    n_dup = int(len(base) * dup_rate)
    dup_idx = rng.choice(base.index.to_numpy(), size=n_dup, replace=False)
    duplicates = base.loc[dup_idx]

    # Subscriptions = recurring charges to detect on Day 3.
    subs, recurring = _subscription_rows(clean, rng, customers_per_subscription)
    subs = subs.assign(txn_type="purchase", status="settled", original_txn_id=None)

    parts = [base, refunds, subs[base.columns], duplicates]
    dirty = pd.concat(parts, ignore_index=True)
    dirty = dirty.sort_values("txn_ts", kind="stable").reset_index(drop=True)

    log = {
        "seed": seed,
        "duplicate_rows_added": int(n_dup),
        "duplicate_txn_ids": sorted(base.loc[dup_idx, "txn_id"].tolist()),
        "refund_original_ids": sorted(base.loc[refund_idx, "txn_id"].tolist()),
        "reversed_txn_ids": sorted(base.loc[reversal_idx, "txn_id"].tolist()),
        "recurring_customers": recurring,
        "recurring_rows_added": int(len(subs)),
    }
    return dirty, log


def save_log(log: dict, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(log, indent=2))
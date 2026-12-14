"""One row per customer, summarising how they spend.

This table is what the Day 2 agent tools will query and what the Day 3 and
Day 5 segmentation and campaign rules will read. It is descriptive only:
no model is trained and no segment labels are assigned yet.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from analytics.spending_metrics import recency_frequency_monetary, utilisation_proxy

NIGHT_HOURS = (22, 5)  # 22:00 through 05:59


def build_customer_profiles(tx: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    p = tx.loc[tx["is_spend"]].copy()
    p["amount"] = p["amount"].astype(float)  # keeps the pivot's 0.0 fill dtype-safe
    hour = p["txn_ts"].dt.hour
    p["is_weekend"] = p["txn_ts"].dt.day_of_week >= 5
    p["is_night"] = (hour >= NIGHT_HOURS[0]) | (hour <= NIGHT_HOURS[1])
    p["is_net"] = p["channel"] == "net"
    p["channel_known"] = p["channel"].isin(["pos", "net"])

    g = p.groupby("customer_id")
    base = g.agg(
        txn_count=("txn_id", "count"),
        median_ticket=("amount", "median"),
        p90_ticket=("amount", lambda s: s.quantile(0.9)),
        avg_distance_km=("distance_km", "mean"),
        distinct_categories=("category_group", "nunique"),
        weekend_share=("is_weekend", "mean"),
        night_share=("is_night", "mean"),
    )

    # Category mix: share of each customer's purchase spend per category group.
    mix = p.pivot_table(
        index="customer_id", columns="category_group", values="amount", aggfunc="sum", fill_value=0.0
    )
    share = mix.div(mix.sum(axis=1), axis=0)
    base["top_category"] = share.idxmax(axis=1)
    base["top_category_share"] = share.max(axis=1)
    base["category_hhi"] = (share**2).sum(axis=1) * 10_000

    # Online share only among transactions whose channel is KNOWN (pos or net).
    known = p[p["channel_known"]].groupby("customer_id")["is_net"].mean()
    base["online_share_known"] = known

    rfm = recency_frequency_monetary(tx).set_index("customer_id")
    util = utilisation_proxy(tx, customers).set_index("customer_id")
    base = base.join(rfm[["recency_days", "monetary"]].rename(columns={"monetary": "net_spend"}))
    base = base.join(util)

    demo = (
        tx.drop_duplicates("customer_id")
        .set_index("customer_id")[["gender", "age_band", "state", "city_pop"]]
    )
    base = base.join(demo)
    base = base.join(
        customers.set_index("customer_id")[
            ["card_product", "credit_limit", "marketing_consent", "dnd_flag"]
        ]
    )
    return base.reset_index()
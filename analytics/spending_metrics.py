"""The 10 spending metrics (pandas versions).

All functions take `tx`, the table returned by `resolve_transactions`, so they
share the same definition of "spend":
  * `spend_amount`: net spend (purchases minus refunds; reversed and fraud = 0)
  * `is_spend`:     True only for genuine settled, non-fraud purchases

Which one to use:
  * money totals        -> sum of `spend_amount`
  * counts / ticket size -> rows where `is_spend` is True
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _purchases(tx: pd.DataFrame) -> pd.DataFrame:
    return tx.loc[tx["is_spend"]]


# 1. Monthly spend and month-over-month growth ---------------------------------
def monthly_spend(tx: pd.DataFrame) -> pd.DataFrame:
    """Net spend and purchase count per month, with MoM growth.

    The final month is flagged `is_partial` when the data stops before month
    end. A partial month always looks like a spending collapse, so analysts
    should filter it out rather than read its growth figure.
    """
    month = tx["txn_ts"].dt.strftime("%Y-%m")
    out = (
        tx.assign(month=month)
        .groupby("month")
        .agg(net_spend=("spend_amount", "sum"), purchases=("is_spend", "sum"))
        .reset_index()
    )
    prev = out["net_spend"].shift()
    out["mom_growth"] = (out["net_spend"] - prev) / prev
    last = tx["txn_ts"].max()
    month_end = last.to_period("M").end_time.normalize()
    out["is_partial"] = (out["month"] == last.strftime("%Y-%m")) & (last.normalize() < month_end)
    return out


# 2. Ticket size ---------------------------------------------------------------
def ticket_size_stats(tx: pd.DataFrame) -> pd.Series:
    """Mean vs median vs tail of purchase size. A big mean/median gap means skew."""
    a = _purchases(tx)["amount"]
    return pd.Series(
        {
            "count": len(a),
            "mean": a.mean(),
            "median": a.median(),
            "p90": a.quantile(0.90),
            "p99": a.quantile(0.99),
            "max": a.max(),
        }
    )


# 3. Category share ------------------------------------------------------------
def category_share(tx: pd.DataFrame) -> pd.DataFrame:
    """Spend share vs transaction share by category group.

    The gap between the two shares is the insight: a category with a larger
    spend share than transaction share has big tickets (e.g. travel).
    """
    out = tx.groupby("category_group").agg(
        spend=("spend_amount", "sum"), txns=("is_spend", "sum")
    )
    out["spend_share"] = out["spend"] / out["spend"].sum()
    out["txn_share"] = out["txns"] / out["txns"].sum()
    return out.sort_values("spend", ascending=False).reset_index()


# 4. Merchant concentration ----------------------------------------------------
def merchant_concentration(tx: pd.DataFrame) -> pd.DataFrame:
    """Herfindahl-Hirschman Index (0-10,000) of merchant spend inside each category.

    HHI = sum of squared merchant shares x 10,000. Near 10,000 means one
    merchant dominates; near 0 means spend is spread thinly. Banks care because
    concentrated categories are easy to partner on, diffuse ones are not.
    """
    spend = (
        tx.groupby(["category_group", "merchant_clean"])["spend_amount"]
        .sum()
        .clip(lower=0)
        .rename("spend")
        .reset_index()
    )
    spend["share"] = spend["spend"] / spend.groupby("category_group")["spend"].transform("sum")
    spend["share_sq"] = spend["share"] ** 2
    out = spend.groupby("category_group").agg(
        n_merchants=("merchant_clean", "nunique"),
        hhi=("share_sq", "sum"),
        top_merchant_share=("share", "max"),
    )
    out["hhi"] = out["hhi"] * 10_000
    top = spend.loc[spend.groupby("category_group")["spend"].idxmax()].set_index("category_group")
    out["top_merchant"] = top["merchant_clean"]
    return out.reset_index()


def top_merchants(tx: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    return (
        tx.groupby("merchant_clean")["spend_amount"].sum().sort_values(ascending=False).head(n).reset_index()
    )


# 5. Customer spend deciles ----------------------------------------------------
def customer_spend_deciles(tx: pd.DataFrame) -> pd.DataFrame:
    """How concentrated is spend across customers? Needs at least 10 customers."""
    totals = tx.groupby("customer_id")["spend_amount"].sum()
    decile = pd.qcut(totals.rank(method="first"), 10, labels=False) + 1
    out = totals.groupby(decile).agg(
        customers="count", total_spend="sum", min_spend="min", max_spend="max"
    )
    out["spend_share"] = out["total_spend"] / out["total_spend"].sum()
    out.index.name = "decile"
    return out.reset_index()


# 6. Weekday / hour pattern ----------------------------------------------------
def spend_by_weekday_hour(tx: pd.DataFrame) -> pd.DataFrame:
    p = _purchases(tx)
    return (
        p.assign(weekday=p["txn_ts"].dt.day_of_week, hour=p["txn_ts"].dt.hour)
        .groupby(["weekday", "hour"])
        .agg(txns=("amount", "size"), spend=("amount", "sum"))
        .reset_index()
    )


# 7. Recency, frequency, monetary ----------------------------------------------
def recency_frequency_monetary(tx: pd.DataFrame, as_of=None) -> pd.DataFrame:
    """Per customer: days since last purchase, purchase count, net spend."""
    as_of = tx["txn_ts"].max() if as_of is None else pd.Timestamp(as_of)
    t = tx.assign(purchase_ts=tx["txn_ts"].where(tx["is_spend"]))
    out = t.groupby("customer_id").agg(
        last_purchase=("purchase_ts", "max"),
        frequency=("is_spend", "sum"),
        monetary=("spend_amount", "sum"),
    )
    out["recency_days"] = (as_of.normalize() - out["last_purchase"].dt.normalize()).dt.days
    return out.reset_index()


# 8. Utilisation proxy ---------------------------------------------------------
def utilisation_proxy(tx: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    """Billing-cycle spend divided by credit limit, per customer.

    It is a PROXY: real utilisation uses the outstanding balance, which also
    depends on payments, and Sparkov has none. Also, the first and last cycles
    may be incomplete.

    A cycle runs from `cycle_day` of one month to the day before `cycle_day`
    of the next. Shifting each timestamp back by (cycle_day - 1) days turns
    that into a plain calendar month, so a simple month label identifies it.
    """
    m = tx.merge(customers[["customer_id", "cycle_day", "credit_limit"]], on="customer_id", how="left")
    shifted = m["txn_ts"] - pd.to_timedelta(m["cycle_day"] - 1, unit="D")
    per_cycle = (
        m.assign(cycle=shifted.dt.strftime("%Y-%m"))
        .groupby(["customer_id", "cycle"])
        .agg(spend=("spend_amount", "sum"), credit_limit=("credit_limit", "first"))
        .reset_index()
    )
    per_cycle["utilisation"] = per_cycle["spend"] / per_cycle["credit_limit"]
    return (
        per_cycle.groupby("customer_id")
        .agg(
            mean_cycle_utilisation=("utilisation", "mean"),
            peak_cycle_utilisation=("utilisation", "max"),
            n_cycles=("cycle", "nunique"),
        )
        .reset_index()
    )


# 9. Data-quality rates --------------------------------------------------------
def data_quality_rates(dirty: pd.DataFrame) -> pd.Series:
    """Duplicate, refund, reversal and fraud rates, measured BEFORE resolution."""
    unique = dirty.drop_duplicates("txn_id")
    purchases = unique[unique["txn_type"] == "purchase"]
    return pd.Series(
        {
            "raw_rows": len(dirty),
            "duplicate_rows": len(dirty) - len(unique),
            "duplicate_rate": (len(dirty) - len(unique)) / len(dirty),
            "refund_rate": (unique["txn_type"] == "refund").sum() / len(purchases),
            "reversal_rate": (purchases["status"] == "reversed").mean(),
            "fraud_rate": purchases["is_fraud"].mean(),
        }
    )


# 10. Distance from home -------------------------------------------------------
def distance_summary(tx: pd.DataFrame) -> pd.DataFrame:
    """Customer-to-merchant distance by category (online charges have no distance)."""
    p = _purchases(tx).dropna(subset=["distance_km"])
    return (
        p.assign(over_100km=p["distance_km"] > 100)
        .groupby("category_group")
        .agg(
            median_km=("distance_km", "median"),
            p90_km=("distance_km", lambda s: s.quantile(0.9)),
            share_over_100km=("over_100km", "mean"),
        )
        .reset_index()
    )
"""Four charts. Each one answers a stated business question."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files, no screen needed
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _save(fig, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def plot_spend_vs_txn_share(share: pd.DataFrame, path) -> Path:
    """Q: Which categories matter more for money than for activity?"""
    s = share.sort_values("spend_share")
    y = np.arange(len(s))
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(y - 0.2, s["spend_share"] * 100, height=0.4, label="Share of spend")
    ax.barh(y + 0.2, s["txn_share"] * 100, height=0.4, label="Share of transactions")
    ax.set_yticks(y, s["category_group"])
    ax.set_xlabel("%")
    ax.set_title("Where the money goes vs where the activity is")
    ax.legend()
    return _save(fig, path)


def plot_monthly_trend(monthly: pd.DataFrame, path) -> Path:
    """Q: Is spending growing? (Partial months are excluded on purpose.)"""
    m = monthly[~monthly["is_partial"]]
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(m["month"], m["net_spend"] / 1e6, marker="o")
    ax.set_ylabel("Net spend ($ million)")
    ax.set_title("Monthly net spend (complete months only)")
    ax.tick_params(axis="x", rotation=60)
    return _save(fig, path)


def plot_ticket_distribution(tx: pd.DataFrame, path) -> Path:
    """Q: How skewed is purchase size? Log axis, because a linear one hides the tail."""
    a = tx.loc[tx["is_spend"], "amount"]
    bins = np.logspace(np.log10(max(a.min(), 0.5)), np.log10(a.max()), 60)
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.hist(a, bins=bins)
    ax.set_xscale("log")
    ax.axvline(a.median(), linestyle="--", label=f"median ${a.median():,.0f}")
    ax.axvline(a.quantile(0.99), linestyle=":", label=f"p99 ${a.quantile(0.99):,.0f}")
    ax.set_xlabel("Purchase amount ($, log scale)")
    ax.set_ylabel("Transactions")
    ax.set_title("Purchase size distribution")
    ax.legend()
    return _save(fig, path)


def plot_weekday_hour_heatmap(wh: pd.DataFrame, path) -> Path:
    """Q: When do customers spend? (Informs campaign send times.)"""
    grid = wh.pivot(index="weekday", columns="hour", values="txns").reindex(
        index=range(7), columns=range(24)
    ).fillna(0)
    fig, ax = plt.subplots(figsize=(9, 3.5))
    im = ax.imshow(grid.to_numpy(), aspect="auto")
    ax.set_yticks(range(7), DAYS)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel("Hour of day")
    ax.set_title("Transactions by weekday and hour")
    fig.colorbar(im, ax=ax, label="Transactions")
    return _save(fig, path)
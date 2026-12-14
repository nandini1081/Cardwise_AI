"""SQLite storage plus SQL versions of three metrics.

Why compute metrics twice (pandas and SQL)? Two independent implementations
that must agree catch bugs neither would catch alone, and you practise
window functions, which pandas hides from you.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


def _sqlite_ready(df: pd.DataFrame) -> pd.DataFrame:
    """SQLite has no datetime or categorical type: store them as text."""
    out = df.copy()
    for col in out.select_dtypes(include=["datetime", "datetimetz"]).columns:
        out[col] = out[col].dt.strftime("%Y-%m-%d %H:%M:%S")
    for col in out.select_dtypes(include="category").columns:
        out[col] = out[col].astype(object)
    return out


def write_tables(conn: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> None:
    for name, df in tables.items():
        _sqlite_ready(df).to_sql(name, conn, if_exists="replace", index=False, chunksize=50_000)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_customer ON transactions(customer_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_ts ON transactions(txn_ts)")
    conn.commit()


def run_query(conn: sqlite3.Connection, sql: str, params: dict | None = None) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params or {})


# Metric 1: monthly spend, with growth from the LAG window function.
SQL_MONTHLY_SPEND = """
WITH m AS (
    SELECT substr(txn_ts, 1, 7) AS month,
           SUM(spend_amount)    AS net_spend,
           SUM(is_spend)        AS purchases
    FROM transactions
    GROUP BY month
)
SELECT month, net_spend, purchases,
       (net_spend - LAG(net_spend) OVER (ORDER BY month))
         / LAG(net_spend) OVER (ORDER BY month) AS mom_growth
FROM m
ORDER BY month
"""

# Metric 3: category share, using a window over the aggregate for the totals.
SQL_CATEGORY_SHARE = """
SELECT category_group,
       SUM(spend_amount) AS spend,
       SUM(is_spend)     AS txns,
       SUM(spend_amount) * 1.0 / SUM(SUM(spend_amount)) OVER () AS spend_share,
       SUM(is_spend)     * 1.0 / SUM(SUM(is_spend))     OVER () AS txn_share
FROM transactions
GROUP BY category_group
ORDER BY spend DESC
"""

# Metric 7: recency / frequency / monetary. :as_of is a bound parameter.
SQL_RFM = """
SELECT customer_id,
       CAST(julianday(date(:as_of))
            - julianday(date(MAX(CASE WHEN is_spend = 1 THEN txn_ts END))) AS INTEGER) AS recency_days,
       SUM(is_spend)     AS frequency,
       SUM(spend_amount) AS monetary
FROM transactions
GROUP BY customer_id
ORDER BY customer_id
"""
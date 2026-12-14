"""Cleaning and feature derivation for the Sparkov credit card transactions.

Design rules
------------
* Every function takes a DataFrame and returns a NEW one (nothing is mutated).
* Derived columns are created BEFORE the source columns are dropped.
* Cleaning does not remove fraud rows; `is_fraud` stays as a flag and the
  analysis layer decides whether to exclude it.
"""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

SALT = "cardwise"  # demo value; in real use load it from an environment variable
EARTH_RADIUS_KM = 6371.0

AGE_BINS = [0, 18, 25, 35, 45, 55, 65, 200]
AGE_LABELS = ["<18", "18-24", "25-34", "35-44", "45-54", "55-64", "65+"]

RENAMES = {"amt": "amount", "trans_num": "txn_id"}

# Dropped last, after every derived column exists.
DROP_COLUMNS = [
    "Unnamed: 0",             # row index
    "cc_num",                 # replaced by customer_id
    "first", "last",          # personal names
    "street", "zip",          # personal identifiers
    "lat", "long",            # used for distance_km, then dropped
    "merch_lat", "merch_long",
    "unix_time",              # redundant (see unix_time_mismatch)
    "trans_date_trans_time",  # replaced by txn_ts
    "dob",                    # replaced by age_band
    "merchant",               # replaced by merchant_clean
]


def make_customer_id(cc_num: pd.Series, salt: str = SALT) -> pd.Series:
    """Pseudonymise card numbers: 'cust_' + first 12 hex chars of a salted SHA-256.

    Hashes only the distinct values (about 1,000), then maps them back,
    which is far faster than hashing every row.
    """
    as_text = cc_num.astype(str)
    lookup = {
        value: "cust_" + hashlib.sha256(f"{salt}{value}".encode()).hexdigest()[:12]
        for value in as_text.unique()
    }
    return as_text.map(lookup)


def parse_timestamps(df: pd.DataFrame) -> pd.DataFrame:
    """Add `txn_ts` (datetime) parsed from `trans_date_trans_time`."""
    return df.assign(txn_ts=pd.to_datetime(df["trans_date_trans_time"]))


def add_age_band(df: pd.DataFrame, as_of: str | pd.Timestamp | None = None) -> pd.DataFrame:
    """Add `age_band` from `dob`.

    Age is measured at one fixed date (`as_of`, default = last transaction in
    the data), so a customer never changes band inside the dataset.
    Exact age: subtract one year if the birthday has not happened yet.
    """
    as_of = df["txn_ts"].max() if as_of is None else pd.Timestamp(as_of)
    dob = pd.to_datetime(df["dob"])
    had_birthday = (as_of.month > dob.dt.month) | (
        (as_of.month == dob.dt.month) & (as_of.day >= dob.dt.day)
    )
    age = as_of.year - dob.dt.year - (~had_birthday).astype(int)
    return df.assign(age_band=pd.cut(age, bins=AGE_BINS, labels=AGE_LABELS, right=False))


def add_category_fields(df: pd.DataFrame) -> pd.DataFrame:
    """Add `channel` (pos / net / unknown) and `category_group` (suffix removed).

    Only categories ending in `_pos` or `_net` carry channel information;
    everything else is 'unknown', never guessed.
    """
    category = df["category"].str.lower()
    channel = np.select(
        [category.str.endswith("_pos"), category.str.endswith("_net")],
        ["pos", "net"],
        default="unknown",
    )
    group = category.str.replace(r"_(pos|net)$", "", regex=True)
    return df.assign(channel=channel, category_group=group)


def add_merchant_clean(df: pd.DataFrame) -> pd.DataFrame:
    """Add `merchant_clean`: the merchant name without the 'fraud_' prefix."""
    return df.assign(merchant_clean=df["merchant"].str.replace(r"^fraud_", "", regex=True))


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km. Works on scalars or whole columns."""
    lat1, lon1, lat2, lon2 = (np.radians(x) for x in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def add_distance_km(df: pd.DataFrame) -> pd.DataFrame:
    """Add `distance_km` between the customer's home and the merchant."""
    return df.assign(
        distance_km=haversine_km(df["lat"], df["long"], df["merch_lat"], df["merch_long"])
    )


def unix_time_mismatch(df: pd.DataFrame, tolerance_s: int = 1) -> int:
    """Count rows where `unix_time` disagrees with `txn_ts` (read as UTC).

    Run it on the real file before relying on unix_time. A non-zero count
    means the column is unreliable and `txn_ts` should be trusted instead.
    """
    from_ts = (df["txn_ts"] - pd.Timestamp("1970-01-01")).dt.total_seconds()
    return int(((from_ts - df["unix_time"]).abs() > tolerance_s).sum())


def drop_columns(df: pd.DataFrame, columns: list[str] = DROP_COLUMNS) -> pd.DataFrame:
    """Drop columns. Strict: a missing column raises KeyError, so typos are caught."""
    return df.drop(columns=columns)


def clean_transactions(raw: pd.DataFrame) -> pd.DataFrame:
    """Full cleaning pipeline. Leaves `raw` untouched."""
    df = parse_timestamps(raw)
    df = df.assign(customer_id=make_customer_id(df["cc_num"]))
    df = add_age_band(df)
    df = add_category_fields(df)
    df = add_merchant_clean(df)
    df = add_distance_km(df)
    df = df.rename(columns=RENAMES)
    return drop_columns(df)


def dedupe_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Remove rows that repeat an existing `txn_id`, keeping the first.

    A real transaction ID is unique, so a repeated ID means the same
    transaction was recorded twice and would otherwise be counted twice.
    """
    return df.drop_duplicates(subset="txn_id", keep="first").reset_index(drop=True)


def resolve_transactions(dirty: pd.DataFrame) -> pd.DataFrame:
    """Turn a transaction table that may contain defects into an analysis-ready one.

    Rules (each one is a business decision, written down on purpose):
      1. Duplicates: rows sharing a `txn_id` are the same event posted twice,
         so keep the first and drop the rest.
      2. `spend_amount` is the amount that counts as customer spend:
           * settled, non-fraud purchase  -> +amount
           * refund                       -> amount (already negative), so spend is net of refunds
           * reversed purchase            -> 0 (the authorisation was cancelled, no money moved)
           * fraud-flagged purchase       -> 0 (disputed spend is not real engagement)
      3. `is_spend` marks rows that are genuine purchases; use it for ticket-size
         and transaction-count metrics (refunds are not purchases).
    """
    df = dirty.drop_duplicates(subset="txn_id", keep="first")
    is_purchase = (
        (df["txn_type"] == "purchase")
        & (df["status"] == "settled")
        & (df["is_fraud"] == 0)
    )
    is_refund = df["txn_type"] == "refund"
    spend = np.where(is_purchase | is_refund, df["amount"], 0.0)
    return df.assign(spend_amount=spend, is_spend=is_purchase).reset_index(drop=True)
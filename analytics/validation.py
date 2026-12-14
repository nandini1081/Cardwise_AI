"""Check the cleaning rules against the ground-truth log from inject_defects."""
from __future__ import annotations

import pandas as pd


def check_resolution_against_log(dirty: pd.DataFrame, resolved: pd.DataFrame, log: dict) -> dict[str, bool]:
    """Return {check_name: passed}. Every value should be True.

    This is the payoff of injecting defects on purpose: we know exactly what
    was planted, so we can assert the cleaning removed or neutralised exactly that.
    """
    reversed_ids = set(log["reversed_txn_ids"])
    refunds = resolved[resolved["txn_type"] == "refund"]
    return {
        "duplicates_removed": len(dirty) - len(resolved) == log["duplicate_rows_added"],
        "txn_ids_unique": bool(resolved["txn_id"].is_unique),
        "reversal_count_matches": int((resolved["status"] == "reversed").sum()) == len(reversed_ids),
        "reversals_have_zero_spend": bool(
            (resolved.loc[resolved["txn_id"].isin(reversed_ids), "spend_amount"] == 0).all()
        ),
        "refund_count_matches": len(refunds) == len(log["refund_original_ids"]),
        "refunds_reduce_spend": bool((refunds["spend_amount"] < 0).all()),
        "fraud_has_zero_spend": bool(
            (resolved.loc[resolved["is_fraud"] == 1, "spend_amount"] == 0).all()
        ),
    }
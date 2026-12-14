# Day 1 code walkthrough: what each piece does and why

Data flow:
`raw CSV -> clean_transactions -> build_customers -> inject_defects -> resolve_transactions -> validate -> metrics -> profiles -> SQLite + charts`

## analytics/transaction_cleaning.py
| Function | What | Why |
|---|---|---|
| `make_customer_id` | Salted SHA-256 of the card number, `cust_` + 12 hex chars | Pseudonymisation. The salt stops someone brute-forcing card numbers from the hash. Hashing only the ~1,000 distinct values and mapping back is far faster than hashing 1.3M rows |
| `parse_timestamps` | Adds `txn_ts` | One trusted time column, so `unix_time` can go |
| `add_age_band` | Exact age at one fixed date, then `pd.cut` | Exact age respects birthdays. A fixed date means a customer never changes band. `right=False` makes 18 land in `18-24`, 17 in `<18` |
| `add_category_fields` | `channel` via `endswith`, `category_group` via regex | `endswith` matches the real suffix only (`contains('net')` would misfire on `internet_services`). Unsuffixed categories stay `unknown`, never guessed |
| `add_merchant_clean` | Strips `fraud_` prefix | The prefix is a dataset artefact and would mislead anyone reading merchant names |
| `haversine_km`, `add_distance_km` | Great-circle distance with numpy | Subtracting lat/long gives degrees, not km. Vectorised so it runs on all rows at once |
| `unix_time_mismatch` | Counts rows where `unix_time` disagrees with `txn_ts` | A check you run, not an assumption. A non-zero result means trust `txn_ts` |
| `drop_columns` | Strict `drop(columns=...)` | Strict on purpose: a typo or missing column raises instead of silently passing |
| `clean_transactions` | Chains the steps, never mutates input | Derived columns are made before their source columns are dropped. Each step returns a new DataFrame (`assign`), so callers' data is safe |
| `resolve_transactions` | Dedupe on `txn_id`, then compute `spend_amount` and `is_spend` | The single place that defines what "spend" means: settled non-fraud purchase counts, refunds subtract, reversed and fraud count as 0. Every metric reuses it, so definitions can never drift apart |

## analytics/enrichment.py
- **`build_customers`**: limit = the larger of (p90 monthly spend x a product-dependent factor) and (1.2 x the customer's biggest month), floored at 2,000, rounded up to 1,000. *Why:* a random limit would put people far over limit and make utilisation meaningless. Anchoring on own spend keeps it believable, the factor adds variety, Premium gets more headroom like in real life. All randomness comes from one `default_rng(seed)` called in a fixed order, so the same seed always gives the same table. Consent (70%) and DND (10%) are drawn independently on purpose.
- **`inject_defects`**: plants duplicates (exact copies), refunds (new negative rows 1-14 days later with `original_txn_id`), reversals (status flipped, no new row), and monthly subscriptions. Returns the dirty table plus a **log of exactly what was planted**. *Why:* Sparkov is perfectly clean, so cleaning logic would otherwise never be exercised, and with a log we can prove it works.

## analytics/validation.py
`check_resolution_against_log` asserts duplicates removed, IDs unique, reversal and refund counts match, refunds reduce spend, fraud has zero spend. The pipeline stops if any check fails. This turns "I think the cleaning works" into evidence.

## analytics/spending_metrics.py (the 10 metrics)
1. `monthly_spend`: net spend, purchases, growth, partial-month flag. *Why the flag:* the last month is incomplete and would look like a collapse.
2. `ticket_size_stats`: mean, median, p90, p99, max. *Why:* the mean/median gap is the skew signal.
3. `category_share`: spend share vs transaction share. *Why:* the gap reveals big-ticket categories.
4. `merchant_concentration` and `top_merchants`: HHI per category. *Why:* concentrated categories are easy to partner on.
5. `customer_spend_deciles`: how concentrated spend is across customers.
6. `spend_by_weekday_hour`: timing pattern, useful for campaign send times.
7. `recency_frequency_monetary`: days since last purchase, count, net spend.
8. `utilisation_proxy`: cycle spend / limit. Shifting timestamps back by `cycle_day - 1` days turns any billing cycle into a plain calendar month, so grouping stays simple.
9. `data_quality_rates`: duplicate, refund, reversal, fraud rates, measured **before** resolution.
10. `distance_summary`: distance from home by category, share over 100 km.

## analytics/customer_profiling.py
One row per customer: ticket stats, category mix (top category, its share, HHI), weekend and night share, online share among *known-channel* transactions only, RFM, utilisation, demographics, card, consent. Descriptive only: no segment labels (Day 3) and no model. Day 2 agent tools will read this table.

## database/db.py
Writes tables to SQLite (datetimes and categoricals converted to text, since SQLite has no such types), and holds SQL versions of three metrics: monthly spend (`LAG` window function), category share (window over an aggregate), RFM (`julianday` date arithmetic, bound `:as_of` parameter). `tests/test_sqlite_parity.py` asserts pandas and SQL agree.

## analytics/charts.py
Four charts, each answering a question: spend vs transaction share, monthly trend (complete months only), purchase size on a log axis, weekday-by-hour heatmap.

## run_pipeline.py
`main()` orchestrates everything. `argparse` makes paths configurable. `if __name__ == "__main__"` stops it running when imported (like Java's `main`).

## Tests (44)
- `test_cleaning.py`: each cleaning function on hand-made rows, including boundary ages and the "internet_services" trap.
- `test_enrichment.py`: customers table rules, seed reproducibility, injection counts, resolution against the log.
- `test_metrics.py`: a 7-row dataset with every answer worked out by hand (documented in the file header).
- `test_sqlite_parity.py`: pandas vs SQL.
Tests use synthetic frames only, never the real dataset.
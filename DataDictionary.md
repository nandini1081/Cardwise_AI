# Data dictionary

Source: Sparkov simulated credit card transactions (Kaggle), `fraudTrain.csv`.
1,296,675 rows, 981 cards, 14 categories, 2019-01-01 to 2020-06-21. No nulls, no duplicate `trans_num`.

## 1. Raw columns: what happened to each

| Raw column | Decision | Why |
|---|---|---|
| `Unnamed: 0` | drop | Row index, no information |
| `trans_date_trans_time` | transform -> `txn_ts` | Parsed to datetime, original dropped |
| `cc_num` | transform -> `customer_id` | Salted SHA-256, first 12 hex chars with `cust_` prefix. Card number never travels past cleaning |
| `merchant` | transform -> `merchant_clean` | `fraud_` prefix is a dataset artefact, stripped |
| `category` | keep, plus `category_group`, `channel` | Stand-in for MCC. `_pos`/`_net` suffix carries channel for 6 of 14 categories only |
| `amt` | rename -> `amount` | Always >= 1.00 in the raw data (no refunds exist) |
| `first`, `last`, `street`, `zip` | drop | Personal identifiers, no analytical value |
| `gender` | keep | Descriptive charts only. **Never used in eligibility or targeting rules** |
| `city`, `state` | keep | Readable geography |
| `lat`, `long`, `merch_lat`, `merch_long` | transform -> `distance_km`, then drop | Haversine distance replaces four raw columns |
| `city_pop` | keep | Heavily skewed (median 2,456, max ~2.9M): bucket before use |
| `job` | keep | High cardinality, low value. Drop later if unused |
| `dob` | transform -> `age_band`, then drop | Age measured at the last transaction date, so a customer never changes band |
| `trans_num` | rename -> `txn_id` | Deduplication key |
| `unix_time` | drop | Redundant. Run `unix_time_mismatch` on the real file first: a non-zero count means the column is unreliable and `txn_ts` is trusted instead |
| `is_fraud` | keep as flag | Fraud rows are excluded from spend (`spend_amount` = 0), never deleted |

## 2. Derived and enriched columns

| Column | Table | Meaning |
|---|---|---|
| `category_group` | transactions | `category` without `_pos`/`_net` (14 -> 11 groups) |
| `channel` | transactions | `pos`, `net`, or `unknown`. Unknown is **missing information**, never guessed |
| `distance_km` | transactions | Great-circle km from customer to merchant. NaN for injected online subscriptions |
| `age_band` | transactions | `<18`, `18-24`, `25-34`, `35-44`, `45-54`, `55-64`, `65+` |
| `txn_type` | transactions | `purchase` or `refund` (injected) |
| `status` | transactions | `settled` or `reversed` (injected) |
| `original_txn_id` | transactions | For refunds: the purchase being refunded |
| `spend_amount` | transactions | Net spend: settled non-fraud purchase = amount, refund = negative amount, reversed or fraud = 0 |
| `is_spend` | transactions | True only for genuine settled non-fraud purchases. Use for counts and ticket size |

## 3. `customers` (synthetic, seed 42)

| Column | Rule |
|---|---|
| `customer_id` | One row per pseudonymised card |
| `card_product` | Classic 60% / Rewards 30% / Premium 10% |
| `credit_limit` | max(p90 monthly spend x factor, 1.2 x peak month, 2,000), rounded up to 1,000. Factor: Classic 1.5-2.5, Rewards 2.0-3.5, Premium 3.0-5.0 |
| `cycle_day` | 1-28 |
| `marketing_consent` | True for ~70% |
| `dnd_flag` | True for ~10%, independent of consent |

## 4. `customer_profiles`
One row per customer: `txn_count`, `median_ticket`, `p90_ticket`, `avg_distance_km`, `distinct_categories`, `weekend_share`, `night_share` (22:00-05:59), `top_category`, `top_category_share`, `category_hhi`, `online_share_known` (among pos/net transactions only), `recency_days`, `net_spend`, `mean_cycle_utilisation`, `peak_cycle_utilisation`, `n_cycles`, demographics, card product, limit, consent, DND.

## 5. Injected defects (ground truth in `data/processed/injection_log.json`)
0.5% exact duplicates, 200 refunds (full amount, 1-14 days later), 100 reversals, 3 subscription merchants (StreamFlix, FitClub Gym, CloudStore) billing 40 customers each, monthly, same amount.
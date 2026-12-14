# Glossary (Tier A terms: the ones that appear in the code)

For each term: meaning, then **in my data**.

- **Authorization vs settlement.** Authorization is the bank approving and holding the amount at purchase time. Settlement is the money actually moving, usually 1-3 days later. *In my data:* missing. Sparkov has one row per transaction. I model the difference with `status` (`settled` / `reversed`).
- **Reversal.** An authorization cancelled before settlement, so no money moves. *In my data:* injected. `status = 'reversed'`, `spend_amount = 0`. It must not count as spend.
- **Refund.** A new credit after a settled purchase. *In my data:* injected as a negative-amount row with `original_txn_id`. It **reduces** net spend.
- **MCC (merchant category code).** A 4-digit code classifying a merchant's business. *In my data:* missing. `category` is a coarse stand-in (14 values), and one category covers many real MCCs.
- **Card-present vs card-not-present.** In-store vs online. Online carries higher fraud and chargeback risk, and some cards reward it differently. *In my data:* only in the `_pos`/`_net` suffix of 6 categories; `unknown` for the other 8.
- **Billing cycle / statement date.** The window whose spend is totalled on one statement. *In my data:* generated (`cycle_day`, 1-28).
- **Credit limit and utilisation.** Utilisation = balance / limit. High utilisation signals risk, low signals room for offers. *In my data:* limit is generated. Utilisation is a **proxy** (cycle spend / limit), since there are no balances or payments.
- **Recurring payment.** Same merchant, similar amount, regular interval. *In my data:* none in the raw file (merchants look randomly assigned), so three subscriptions are injected for Day 3 detection.
- **Rewards / cashback.** Points or money back by category or card tier. *In my data:* missing. Day 4 documents will define it.
- **Marketing consent and DND.** Whether we may contact the customer. A hard rule, not a suggestion. *In my data:* generated, and enforced deterministically on Day 5.
- **RFM.** Recency, frequency, monetary value per customer. *In my data:* computed in `recency_frequency_monetary`.

# Tier B (one line each)
- **Revolving credit / APR / minimum due:** unpaid balances carry interest. Not modelled (no payments).
- **EMI conversion:** turning a large purchase into instalments. A campaign idea for big-ticket travel.
- **Issuer / acquirer / network / interchange:** issuer = my bank, acquirer = merchant's bank, network = Visa/Mastercard/RuPay, interchange = fee paid to the issuer.
- **Chargeback:** a customer dispute that pulls a transaction back.
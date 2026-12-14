import pandas as pd
import pytest

from analytics.transaction_cleaning import (
    DROP_COLUMNS,
    add_age_band,
    add_category_fields,
    add_merchant_clean,
    clean_transactions,
    drop_columns,
    haversine_km,
    make_customer_id,
    parse_timestamps,
    unix_time_mismatch,
)


def sample_frame() -> pd.DataFrame:
    """Two rows with every raw Sparkov column."""
    return pd.DataFrame(
        {
            "Unnamed: 0": [0, 1],
            "trans_date_trans_time": ["2019-01-01 00:00:18", "2019-01-01 00:00:44"],
            "cc_num": [4111111111111111, 5500005555555559],
            "merchant": ["fraud_Rippin, Kub and Mann", "fraud_Heller-Gutmann"],
            "category": ["grocery_pos", "travel"],
            "amt": [4.97, 107.23],
            "first": ["Jennifer", "Stephanie"],
            "last": ["Banks", "Gill"],
            "gender": ["F", "F"],
            "street": ["561 Perry Cove", "43039 Riley Greens"],
            "city": ["Moravian Falls", "Orient"],
            "state": ["NC", "WA"],
            "zip": [28654, 99160],
            "lat": [36.0788, 48.8878],
            "long": [-81.1781, -118.2105],
            "city_pop": [3495, 149],
            "job": ["Psychologist", "Special educational needs teacher"],
            "dob": ["1988-03-09", "1978-06-21"],
            "trans_num": ["abc", "def"],
            "unix_time": [1546300818, 1546300844],  # consistent with txn_ts read as UTC
            "merch_lat": [36.011293, 49.159047],
            "merch_long": [-82.048315, -118.186462],
            "is_fraud": [0, 0],
        }
    )


# ---- make_customer_id -------------------------------------------------------
def test_same_card_same_id():
    ids = make_customer_id(pd.Series([4111, 4111, 5500]))
    assert ids[0] == ids[1]


def test_different_cards_differ():
    ids = make_customer_id(pd.Series([4111, 5500]))
    assert ids[0] != ids[1]


def test_format():
    ids = make_customer_id(pd.Series([4111]))
    assert ids[0].startswith("cust_") and len(ids[0]) == len("cust_") + 12


def test_salt_changes_id():
    a = make_customer_id(pd.Series([4111]), salt="a")
    b = make_customer_id(pd.Series([4111]), salt="b")
    assert a[0] != b[0]


# ---- add_age_band -----------------------------------------------------------
@pytest.mark.parametrize(
    "dob, expected",
    [
        ("2002-06-22", "<18"),    # turns 18 tomorrow -> still 17
        ("2002-06-21", "18-24"),  # turns 18 on the as_of date
        ("2003-06-22", "<18"),    # age 16
        ("1990-01-01", "25-34"),  # age 30
        ("1950-01-01", "65+"),    # age 70
    ],
)
def test_age_band(dob, expected):
    df = pd.DataFrame({"dob": [dob], "txn_ts": [pd.Timestamp("2020-06-21")]})
    assert add_age_band(df, as_of="2020-06-21")["age_band"].iloc[0] == expected


def test_age_band_missing_dob_is_nan():
    df = pd.DataFrame({"dob": [None], "txn_ts": [pd.Timestamp("2020-06-21")]})
    assert pd.isna(add_age_band(df, as_of="2020-06-21")["age_band"].iloc[0])


# ---- add_category_fields ----------------------------------------------------
def test_channel_and_group():
    df = pd.DataFrame({"category": ["grocery_pos", "shopping_net", "travel", "internet_services"]})
    out = add_category_fields(df)
    assert out["channel"].tolist() == ["pos", "net", "unknown", "unknown"]
    assert out["category_group"].tolist() == ["grocery", "shopping", "travel", "internet_services"]


# ---- add_merchant_clean -----------------------------------------------------
def test_merchant_prefix_removed():
    df = pd.DataFrame({"merchant": ["fraud_Rippin, Kub and Mann", "NoPrefix Ltd"]})
    assert add_merchant_clean(df)["merchant_clean"].tolist() == ["Rippin, Kub and Mann", "NoPrefix Ltd"]


# ---- haversine_km -----------------------------------------------------------
def test_distance_zero_for_same_point():
    assert haversine_km(28.6, 77.2, 28.6, 77.2) == pytest.approx(0)


def test_distance_delhi_mumbai():
    d = haversine_km(28.6139, 77.2090, 19.0760, 72.8777)
    assert d == pytest.approx(1150, rel=0.03)  # about 1,150 km straight-line


# ---- unix_time_mismatch -----------------------------------------------------
def test_unix_time_consistent_is_zero():
    assert unix_time_mismatch(parse_timestamps(sample_frame())) == 0


def test_unix_time_inconsistent_is_counted():
    df = sample_frame()
    df.loc[0, "unix_time"] = 1325376018  # a different year
    assert unix_time_mismatch(parse_timestamps(df)) == 1


# ---- drop_columns -----------------------------------------------------------
def test_dropped_columns_are_gone():
    out = drop_columns(sample_frame())
    assert not set(DROP_COLUMNS) & set(out.columns)
    assert {"gender", "city", "is_fraud"} <= set(out.columns)


def test_drop_columns_is_strict():
    with pytest.raises(KeyError):
        drop_columns(sample_frame().drop(columns=["zip"]))


# ---- clean_transactions -----------------------------------------------------
def test_pipeline_does_not_mutate_input():
    raw = sample_frame()
    before = raw.columns.tolist()
    clean_transactions(raw)
    assert raw.columns.tolist() == before


def test_pipeline_output_columns():
    out = clean_transactions(sample_frame())
    assert set(out.columns) == {
        "amount", "txn_id", "txn_ts", "customer_id", "age_band", "channel",
        "category_group", "category", "merchant_clean", "distance_km",
        "gender", "city", "state", "city_pop", "job", "is_fraud",
    }
    assert "cc_num" not in out.columns
    assert out["distance_km"].gt(0).all()
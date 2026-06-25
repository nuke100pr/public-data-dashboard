"""Unit tests for validation rules (no database). SYNTHETIC rows only."""
from datetime import date

import pandas as pd
from pdd_pipeline.parse import PARSED_COLUMNS
from pdd_pipeline.quality import validate_and_clean


def frame(rows):
    base = {c: None for c in PARSED_COLUMNS}
    out = []
    for i, r in enumerate(rows, 1):
        rec = {**base, "state": "Test State", "district": "Test District", "market": "TEST MARKET A",
               "commodity": "Tomato", "variety": "Hybrid", "grade": "FAQ", "arrival_date_raw": "01/01/2025",
               "min_price_raw": "1000", "max_price_raw": "1400", "modal_price_raw": "1200",
               "raw_file_id": 1, "source_row_number": i}
        rec.update(r)
        out.append(rec)
    return pd.DataFrame(out, columns=PARSED_COLUMNS)


def reasons(q):
    return [r for rs in q.rejected["reject_reasons"] for r in rs]


def test_valid_row_accepted_and_typed():
    q = validate_and_clean(frame([{}]), date(2025, 1, 2))
    assert len(q.accepted) == 1 and q.rejected.empty
    row = q.accepted.iloc[0]
    assert row["arrival_date"] == date(2025, 1, 1)
    assert row["modal_price"] == 1200.0 and row["market_n"] == "TEST MARKET A"


def test_missing_required_rejected():
    q = validate_and_clean(frame([{"market": "  "}]), date(2025, 1, 2))
    assert reasons(q) == ["missing_required"]


def test_bad_and_future_dates_rejected():
    q = validate_and_clean(frame([{"arrival_date_raw": "31/02/2025"}, {"arrival_date_raw": "01/01/2030"},
                                  {"arrival_date_raw": "15/06/1990"}]), date(2025, 1, 2))
    assert sorted(reasons(q)) == ["bad_date", "date_out_of_range", "date_out_of_range"]


def test_zero_price_rejected_not_stored_as_zero():
    q = validate_and_clean(frame([{"modal_price_raw": "0"}]), date(2025, 1, 2))
    assert reasons(q) == ["price_non_positive"] and q.accepted.empty


def test_missing_price_stays_null():
    q = validate_and_clean(frame([{"modal_price_raw": None}]), date(2025, 1, 2))
    assert len(q.accepted) == 1 and pd.isna(q.accepted.iloc[0]["modal_price"])


def test_unparseable_price_flagged_and_no_price_rejected():
    q = validate_and_clean(frame([{"modal_price_raw": "NR"},
                                  {"min_price_raw": "-", "max_price_raw": "NA", "modal_price_raw": "NR"}]),
                           date(2025, 1, 2))
    assert "price_unparseable" in q.accepted.iloc[0]["quality_flags"]
    assert "no_price" in reasons(q)


def test_price_order_flagged_not_rejected():
    q = validate_and_clean(frame([{"min_price_raw": "1500"}]), date(2025, 1, 2))
    assert len(q.accepted) == 1 and "price_order" in q.accepted.iloc[0]["quality_flags"]


def test_formatting_corrections_counted():
    q = validate_and_clean(frame([{"modal_price_raw": "1,200", "market": "test   market a."}]), date(2025, 1, 2))
    assert q.corrected == 1 and q.accepted.iloc[0]["modal_price"] == 1200.0
    assert q.accepted.iloc[0]["market_n"] == "TEST MARKET A"


def test_exact_duplicate_dropped_conflicting_quarantined():
    q = validate_and_clean(frame([{}, {}, {"market": "TEST MARKET B"}, {"market": "TEST MARKET B",
                                                                         "modal_price_raw": "1300"}]),
                           date(2025, 1, 2))
    assert q.duplicates_exact == 1
    assert q.duplicates_conflicting == 2
    assert len(q.accepted) == 1
    assert reasons(q).count("duplicate_conflict") == 2


def test_unknown_unit_rejected():
    q = validate_and_clean(frame([{"unit": "Rs./Kg"}, {"unit": "Rs./Quintal"}]), date(2025, 1, 2))
    assert reasons(q) == ["unknown_unit"] and len(q.accepted) == 1


def test_blank_variety_becomes_unspecified():
    q = validate_and_clean(frame([{"variety": None, "grade": ""}]), date(2025, 1, 2))
    assert q.accepted.iloc[0]["variety_n"] == "UNSPECIFIED" and q.accepted.iloc[0]["grade_n"] == "UNSPECIFIED"

"""PySpark vs pandas parity on the same input (SYNTHETIC rows covering every rule)."""
from datetime import date

import pandas as pd
import pytest

pyspark = pytest.importorskip("pyspark")
pytestmark = pytest.mark.spark

from pdd_pipeline.parse import PARSED_COLUMNS  # noqa: E402
from pdd_pipeline.quality import validate_and_clean  # noqa: E402

CASES = [
    {},                                                       # valid
    {},                                                       # exact duplicate of the first
    {"market": "test   market b.", "modal_price_raw": "1,250"},  # formatting corrections
    {"market": "TEST MARKET C", "min_price_raw": "1500"},     # price order flag
    {"market": "TEST MARKET D", "modal_price_raw": "NR"},     # unparseable flag
    {"market": "TEST MARKET E", "modal_price_raw": "0"},      # non-positive reject
    {"market": "TEST MARKET F", "arrival_date_raw": "31/02/2025"},   # bad date
    {"market": "TEST MARKET G", "arrival_date_raw": "01/01/2031"},   # out of range
    {"market": None},                                         # missing required
    {"market": "TEST MARKET H", "unit": "Rs./Kg"},            # unknown unit
    {"market": "TEST MARKET I", "unit": "Rs./Quintal"},       # known unit
    {"market": "TEST MARKET J", "modal_price_raw": "1300"},   # conflicting pair ...
    {"market": "TEST MARKET J", "modal_price_raw": "1350"},   # ... with this one
    {"market": "TEST MARKET K", "variety": None, "grade": " "},
    {"market": "TEST MARKET L", "arrival_date_raw": "2025-01-01"},
    {"market": "TEST MARKET M", "min_price_raw": "-", "max_price_raw": None, "modal_price_raw": ""},
    {"market": "ＴＥＳＴ MARKET N"},                            # full-width -> NFKC
]


def frame():
    rows = []
    for i, c in enumerate(CASES, 1):
        rec = {col: None for col in PARSED_COLUMNS}
        rec.update({"state": "Test State", "district": "Test District", "market": "TEST MARKET A",
                    "commodity": "Tomato", "variety": "Hybrid", "grade": "FAQ", "arrival_date_raw": "01/01/2025",
                    "min_price_raw": "1000", "max_price_raw": "1400", "modal_price_raw": "1200",
                    "raw_file_id": 1, "source_row_number": i})
        rec.update(c)
        rows.append(rec)
    return pd.DataFrame(rows, columns=PARSED_COLUMNS)


COMPARE = ["source_row_number", "state_n", "district_n", "market_n", "commodity_n", "variety_n", "grade_n",
           "arrival_date", "min_price", "max_price", "modal_price", "price_unit", "quality_flags", "record_hash"]


def norm(df: pd.DataFrame, cols) -> list[tuple]:
    out = []
    for r in df[cols].itertuples(index=False):
        t = []
        for v in r:
            if isinstance(v, (list, tuple)) or hasattr(v, "tolist"):
                v = tuple(v.tolist() if hasattr(v, "tolist") else v)
            elif isinstance(v, (bytes, bytearray)):
                v = bytes(v).hex()
            elif v is None or (isinstance(v, float) and v != v):
                v = None
            elif hasattr(v, "date") and not isinstance(v, date):
                v = v.date()
            t.append(v)
        out.append(tuple(t))
    return sorted(out, key=repr)


@pytest.fixture(scope="module")
def spark():
    from pdd_pipeline.spark.cleaning import spark_session

    s = spark_session("pdd-parity-test", master="local[2]")
    yield s
    s.stop()


def test_pandas_and_spark_agree(spark):
    from pdd_pipeline.spark.cleaning import validate_and_clean_spark

    pdf = frame()
    q = validate_and_clean(pdf, date(2025, 1, 2))
    sdf = spark.createDataFrame(pdf.astype(object).where(pdf.notna(), None),
                                schema=", ".join(f"{c} {'long' if c in ('raw_file_id', 'source_row_number') else 'string'}"
                                                 for c in PARSED_COLUMNS))
    acc, rej, stats = validate_and_clean_spark(spark, sdf, date(2025, 1, 2))
    acc_p = acc.toPandas()
    rej_p = rej.toPandas()

    assert norm(acc_p, COMPARE) == norm(q.accepted, COMPARE)
    assert norm(rej_p, ["source_row_number", "reject_reasons"]) == norm(q.rejected, ["source_row_number", "reject_reasons"])
    assert stats["duplicates_exact"] == q.duplicates_exact
    assert stats["duplicates_conflicting"] == q.duplicates_conflicting
    assert stats["corrected"] == q.corrected
    assert stats["rule_counts"] == dict(q.counts)

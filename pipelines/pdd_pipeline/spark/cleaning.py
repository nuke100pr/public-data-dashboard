"""PySpark implementation of validation + cleaning (rules R01–R10), parity-tested against pandas.

Design choices (ADR-004):
* Column expressions only — no row-wise Python UDFs on the fact data.
* Name normalisation needs Unicode NFKC, which Spark SQL lacks. Distinct names are few (thousands),
  so they are collected, normalised in Python with the SAME function as pandas/SQL, and broadcast-joined
  back. That is a small-dimension broadcast join: no shuffle of the large side.
* R10 (conflicting duplicates) needs a groupBy over the natural key: this is the job's main shuffle.
"""
from __future__ import annotations

from datetime import date, timedelta

from pdd_core.normalise import normalise_name
from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from .. import rules as R
from ..quality import _unit_code

SPARK_DATE_FORMATS = ("d/M/yyyy", "yyyy-M-d", "d-M-yyyy")
HASH_SEP = "\u241f"


def spark_session(app: str = "pdd-pipeline", master: str | None = None) -> SparkSession:
    b = (SparkSession.builder.appName(app)
         .config("spark.sql.legacy.timeParserPolicy", "CORRECTED")
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
         .config("spark.sql.adaptive.enabled", "true")
         .config("spark.sql.shuffle.partitions", "8"))
    if master:
        b = b.master(master)
    return b.getOrCreate()


def _name_map(spark: SparkSession, df: DataFrame, col: str) -> DataFrame:
    """Distinct raw values -> normalised (driver-side, tiny), as a broadcastable DataFrame."""
    values = [r[0] for r in df.select(col).where(F.col(col).isNotNull()).distinct().collect()]
    rows = [(v, normalise_name(v)) for v in values]
    schema = f"`{col}` string, `{col}_n` string"
    return F.broadcast(spark.createDataFrame(rows, schema))


def _parse_price(col: str) -> tuple[Column, Column, Column]:
    raw = F.col(col)
    stripped = F.regexp_replace(raw, R.PRICE_STRIP_PATTERN, "")
    value = stripped.cast("double")
    present = raw.isNotNull() & (F.trim(raw) != "")
    unparseable = present & value.isNull()
    reformatted = present & value.isNotNull() & (stripped != F.trim(raw))
    return value, unparseable, reformatted


def validate_and_clean_spark(spark: SparkSession, parsed: DataFrame, ingest_date: date):
    """Returns (accepted DataFrame, rejected DataFrame, stats dict). Same semantics as quality.validate_and_clean."""
    df = parsed
    corrected = F.lit(False)
    for col in R.SOURCE_TEXT_COLUMNS:
        df = df.join(_name_map(spark, df, col), on=col, how="left")
        corrected = corrected | F.coalesce(
            F.col(f"{col}_n").isNotNull() & (F.col(f"{col}_n") != F.upper(F.trim(F.col(col)))), F.lit(False))
    # Materialise now: later column references resolve to the *latest* definition of a column,
    # so evaluating this after the UNSPECIFIED substitution below would change its meaning.
    df = df.withColumn("_names_corrected", corrected)
    corrected = F.col("_names_corrected")
    df = (df.withColumn("variety_n", F.coalesce("variety_n", F.lit(R.UNSPECIFIED)))
            .withColumn("grade_n", F.coalesce("grade_n", F.lit(R.UNSPECIFIED))))

    reasons: list[Column] = []
    flags: list[Column] = []

    missing = F.lit(False)
    for col in R.REQUIRED:
        target = f"{col}_n" if col in R.SOURCE_TEXT_COLUMNS else col
        missing = missing | F.col(target).isNull()
    reasons.append(F.when(missing, F.lit("missing_required")))

    trimmed_date = F.trim(F.col("arrival_date_raw"))
    df = df.withColumn("arrival_date", F.coalesce(*[F.to_date(trimmed_date, f) for f in SPARK_DATE_FORMATS]))
    reasons.append(F.when(F.col("arrival_date_raw").isNotNull() & F.col("arrival_date").isNull(), F.lit("bad_date")))
    corrected = corrected | F.coalesce(F.col("arrival_date").isNotNull() & ~trimmed_date.rlike(r"^\d{2}/\d{2}/\d{4}$"),
                                       F.lit(False))
    upper = ingest_date + timedelta(days=R.MAX_FUTURE_DAYS)
    reasons.append(F.when(F.col("arrival_date").isNotNull() &
                          ((F.col("arrival_date") < F.lit(R.MIN_DATE)) | (F.col("arrival_date") > F.lit(upper))),
                          F.lit("date_out_of_range")))

    any_price = F.lit(False)
    non_positive = F.lit(False)
    for col in R.PRICE_COLUMNS:
        value, unparseable, reformatted = _parse_price(f"{col}_raw")
        df = df.withColumn(f"_{col}", value)
        flags.append(F.when(unparseable, F.lit("price_unparseable")))
        corrected = corrected | F.coalesce(reformatted, F.lit(False))
        non_positive = non_positive | F.coalesce(F.col(f"_{col}") <= 0, F.lit(False))
        any_price = any_price | F.col(f"_{col}").isNotNull()
    # price_unparseable may appear once per price column; pandas appends per column too.
    df = df.withColumn("_any_price", any_price).withColumn("_non_positive", non_positive)
    reasons.append(F.when(~F.col("_any_price"), F.lit("no_price")))
    reasons.append(F.when(F.col("_non_positive"), F.lit("price_non_positive")))
    for col in R.PRICE_COLUMNS:
        df = df.withColumn(col, F.when(F.col(f"_{col}") > 0, F.col(f"_{col}"))).drop(f"_{col}")

    lo, mid, hi = F.col("min_price"), F.col("modal_price"), F.col("max_price")
    flags.append(F.when(F.coalesce((lo > mid) | (mid > hi) | (lo > hi), F.lit(False)), F.lit("price_order")))

    units = [r[0] for r in df.select("unit").where(F.col("unit").isNotNull()).distinct().collect()]
    unit_map = F.broadcast(spark.createDataFrame([(u, _unit_code(u)) for u in units] or [("", None)],
                                                 "unit string, _unit_code string"))
    df = (df.join(unit_map, on="unit", how="left")
            .withColumn("price_unit", F.when(F.col("unit").isNull(), F.lit(R.DEFAULT_UNIT))
                        .otherwise(F.col("_unit_code"))).drop("_unit_code"))
    reasons.append(F.when(F.col("price_unit").isNull(), F.lit("unknown_unit")))

    hash_input = F.concat_ws(HASH_SEP, *[F.coalesce(F.col(c), F.lit("")) for c in R.HASH_COLUMNS])
    df = (df.withColumn("record_hash", F.unhex(F.sha2(hash_input, 256)))
            .withColumn("reject_reasons", F.filter(F.array(*reasons), lambda x: x.isNotNull()))
            .withColumn("quality_flags", F.filter(F.array(*flags), lambda x: x.isNotNull()))
            .withColumn("corrected", corrected)
            .drop("_any_price", "_non_positive", "_names_corrected"))
    df = df.cache()  # reused by four branches below; without cache the lineage is recomputed each time

    rejected = df.where(F.size("reject_reasons") > 0)
    ok = df.where(F.size("reject_reasons") == 0)

    # R09: keep the first copy (by file, row) among identical source rows.
    w_exact = Window.partitionBy(*R.HASH_COLUMNS).orderBy("raw_file_id", "source_row_number")
    ok = ok.withColumn("_rn", F.row_number().over(w_exact))
    duplicates_exact = ok.where("_rn > 1").count()
    ok = ok.where("_rn = 1").drop("_rn")

    # R10: same natural key, different source content -> quarantine all copies (shuffle on the key).
    conflicts = (ok.groupBy(*R.NATURAL_KEY).agg(F.countDistinct("record_hash").alias("_n"))
                   .where("_n > 1").drop("_n"))
    conflicted = (ok.join(conflicts, on=list(R.NATURAL_KEY), how="left_semi")
                    .withColumn("reject_reasons", F.array_union("reject_reasons", F.array(F.lit("duplicate_conflict")))))
    accepted = ok.join(conflicts, on=list(R.NATURAL_KEY), how="left_anti")
    rejected = rejected.unionByName(conflicted)

    stats = {
        "received": df.count(),
        "duplicates_exact": duplicates_exact,
        "duplicates_conflicting": conflicted.count(),
        "corrected": accepted.where("corrected").count(),
    }
    counts: dict[str, int] = {}
    for row in rejected.select(F.explode("reject_reasons").alias("r")).groupBy("r").count().collect():
        counts[row["r"]] = row["count"]
    for row in accepted.select(F.explode("quality_flags").alias("r")).groupBy("r").count().collect():
        counts[row["r"]] = counts.get(row["r"], 0) + row["count"]
    if duplicates_exact:
        counts["duplicate_exact"] = duplicates_exact
    stats["rule_counts"] = counts
    return accepted, rejected, stats

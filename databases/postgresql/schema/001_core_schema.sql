-- =====================================================================
-- Public Data Dashboard — PostgreSQL 16 core schema
-- Applied by the first Alembic revision. Safe to read top to bottom:
--   1. extensions          5. facts (partitioned) + lineage
--   2. users & auth        6. summaries
--   3. sources & datasets  7. product features (dashboards, exports, analyses, experiments)
--   4. reference entities  8. helper functions (partitions, merge, retention)
-- Conventions: snake_case, bigint identity keys, timestamptz in UTC,
-- prices numeric(12,2) and NULL when not reported (never 0).
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS pdd;
SET search_path = pdd, public;

-- 1. Extensions --------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- fuzzy / partial name search (MVP search)
CREATE EXTENSION IF NOT EXISTS citext;     -- case-insensitive e-mail

-- 2. Users & auth ------------------------------------------------------
CREATE TABLE users (
    user_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email          citext      NOT NULL UNIQUE,
    password_hash  text        NOT NULL,                       -- Argon2id
    display_name   text,
    role           text        NOT NULL DEFAULT 'user'
                   CHECK (role IN ('user', 'admin')),
    is_active      boolean     NOT NULL DEFAULT true,
    preferences    jsonb       NOT NULL DEFAULT '{}'::jsonb,   -- UI prefs: language, default state, units display
    created_at     timestamptz NOT NULL DEFAULT now(),
    last_login_at  timestamptz,
    deleted_at     timestamptz                                  -- soft delete; purged by retention job
);

CREATE TABLE user_sessions (
    session_id         uuid        PRIMARY KEY,
    user_id            bigint      NOT NULL REFERENCES users ON DELETE CASCADE,
    refresh_token_hash bytea       NOT NULL UNIQUE,             -- sha256 of the token, never the token
    created_at         timestamptz NOT NULL DEFAULT now(),
    expires_at         timestamptz NOT NULL,
    revoked_at         timestamptz
);
CREATE INDEX ix_user_sessions_user ON user_sessions (user_id);
CREATE INDEX ix_user_sessions_expiry ON user_sessions (expires_at);

CREATE TABLE api_limit_policies (
    policy_id      smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name           text    NOT NULL UNIQUE,                     -- 'anonymous', 'registered', 'export_anonymous'
    requests_per_minute integer NOT NULL CHECK (requests_per_minute > 0),
    max_export_rows     integer CHECK (max_export_rows > 0),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- 3. Sources, datasets, versions --------------------------------------
CREATE TABLE data_sources (
    source_id       smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code            text NOT NULL UNIQUE,                       -- 'ogd_india'
    organisation    text NOT NULL,                              -- shown in the source panel
    homepage_url    text NOT NULL,
    licence_name    text NOT NULL,                              -- 'Government Open Data License – India'
    licence_url     text NOT NULL,
    terms_notes     text,                                       -- rate limits, scraping rules
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE datasets (
    dataset_id        smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id         smallint NOT NULL REFERENCES data_sources,
    code              text NOT NULL UNIQUE,                     -- 'agmarknet_daily_prices'
    title             text NOT NULL,
    description       text,
    original_url      text NOT NULL,                            -- dataset page shown to users
    api_resource_id   text,                                     -- data.gov.in resource UUID (configurable)
    resource_verified_at timestamptz,                           -- NULL until a human/probe confirmed it
    api_params        jsonb NOT NULL DEFAULT '{}'::jsonb,       -- field map + date filter format found by the probe
    publication_frequency text NOT NULL DEFAULT 'daily',
    expected_lag_days smallint NOT NULL DEFAULT 2,              -- freshness alert threshold
    coverage_notes    text,
    limitations       text,                                     -- shown in UI and exports
    is_public         boolean NOT NULL DEFAULT true,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dataset_versions (
    dataset_version_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_id         smallint NOT NULL REFERENCES datasets,
    version_label      text NOT NULL,                           -- e.g. '2026-12-17T03:10Z#run-812'
    status             text NOT NULL DEFAULT 'building'
                       CHECK (status IN ('building', 'published', 'superseded', 'failed')),
    min_arrival_date   date,
    max_arrival_date   date,
    rows_inserted      bigint NOT NULL DEFAULT 0,
    rows_updated       bigint NOT NULL DEFAULT 0,
    rows_unchanged     bigint NOT NULL DEFAULT 0,
    transform_code_version text NOT NULL,                       -- git SHA of pipeline code
    created_at         timestamptz NOT NULL DEFAULT now(),
    published_at       timestamptz,
    UNIQUE (dataset_id, version_label)
);
CREATE INDEX ix_dataset_versions_published
    ON dataset_versions (dataset_id, published_at DESC) WHERE status = 'published';

-- 4. Reference entities -----------------------------------------------
CREATE TABLE states (
    state_id     smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         text NOT NULL UNIQUE,                          -- canonical display name
    lgd_code     integer UNIQUE,                                -- Local Government Directory code (Stage 2)
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE districts (
    district_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    state_id     smallint NOT NULL REFERENCES states,
    name         text NOT NULL,
    lgd_code     integer UNIQUE,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (state_id, name)
);

CREATE TABLE markets (
    market_id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    district_id  integer NOT NULL REFERENCES districts,
    name         text NOT NULL,
    status       text NOT NULL DEFAULT 'provisional'            -- provisional until reviewed
                 CHECK (status IN ('provisional', 'confirmed', 'merged')),
    merged_into  integer REFERENCES markets,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (district_id, name),
    CHECK ((status = 'merged') = (merged_into IS NOT NULL))
);
CREATE INDEX ix_markets_name_trgm ON markets USING gin (name gin_trgm_ops);

CREATE TABLE commodities (
    commodity_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    category      text,                                         -- cereals, vegetables, pulses …
    source_code   text,                                         -- commodity code if the source provides one
    status        text NOT NULL DEFAULT 'provisional'
                  CHECK (status IN ('provisional', 'confirmed', 'merged')),
    merged_into   integer REFERENCES commodities,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'merged') = (merged_into IS NOT NULL))
);
CREATE INDEX ix_commodities_name_trgm ON commodities USING gin (name gin_trgm_ops);

CREATE TABLE varieties (
    variety_id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    commodity_id  integer NOT NULL REFERENCES commodities,
    name          text NOT NULL,                                -- 'Unspecified' when source is blank
    UNIQUE (commodity_id, name)
);

CREATE TABLE grades (
    grade_id   smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text NOT NULL UNIQUE                             -- 'FAQ', 'Local', 'Unspecified' …
);

CREATE TABLE price_units (
    price_unit_id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code          text NOT NULL UNIQUE,                         -- 'INR_PER_QUINTAL'
    label         text NOT NULL,                                -- '₹ per quintal (100 kg)'
    kg_per_unit   numeric(10,3) NOT NULL CHECK (kg_per_unit > 0)
);

-- Alias tables: map raw (normalised) source names to canonical entities.
-- normalised_name = upper(trim(collapse_whitespace(strip_punctuation(raw)))) — same function in Python.
CREATE TABLE state_aliases (
    normalised_name text PRIMARY KEY,
    state_id        smallint NOT NULL REFERENCES states,
    source          text NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'manual'))
);

CREATE TABLE district_aliases (
    state_id        smallint NOT NULL REFERENCES states,
    normalised_name text NOT NULL,
    district_id     integer NOT NULL REFERENCES districts,
    source          text NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'manual')),
    PRIMARY KEY (state_id, normalised_name)
);

CREATE TABLE market_aliases (
    district_id     integer NOT NULL REFERENCES districts,
    normalised_name text NOT NULL,
    market_id       integer NOT NULL REFERENCES markets,
    source          text NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'manual')),
    PRIMARY KEY (district_id, normalised_name)
);

CREATE TABLE commodity_aliases (
    normalised_name text PRIMARY KEY,                           -- 'TOMATO', 'TAMATAR', 'TOMATOES'
    commodity_id    integer NOT NULL REFERENCES commodities,
    is_search_synonym boolean NOT NULL DEFAULT false,           -- user-facing alternative name
    source          text NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'manual'))
);
CREATE INDEX ix_commodity_aliases_trgm ON commodity_aliases USING gin (normalised_name gin_trgm_ops);
CREATE INDEX ix_commodity_aliases_commodity ON commodity_aliases (commodity_id);

-- 5. Ingestion, lineage and facts -------------------------------------
CREATE TABLE ingestion_jobs (                                   -- a configured, schedulable job
    job_id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_id      smallint NOT NULL REFERENCES datasets,
    name            text NOT NULL UNIQUE,                       -- 'ogd_daily_prices_incremental'
    mode            text NOT NULL CHECK (mode IN ('incremental', 'backfill', 'manual')),
    schedule_cron   text,                                       -- NULL = manual only
    params          jsonb NOT NULL DEFAULT '{}'::jsonb,         -- page size, lookback days …
    is_enabled      boolean NOT NULL DEFAULT true,
    max_retries     smallint NOT NULL DEFAULT 5,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ingestion_runs (                                   -- one execution of a job for a window
    run_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id          integer NOT NULL REFERENCES ingestion_jobs,
    trigger         text NOT NULL CHECK (trigger IN ('schedule', 'manual', 'retry', 'backfill')),
    window_start    date NOT NULL,
    window_end      date NOT NULL,
    status          text NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'skipped')),
    attempt         smallint NOT NULL DEFAULT 1,
    parent_run_id   bigint REFERENCES ingestion_runs,           -- retry chain
    triggered_by    bigint REFERENCES users,
    pages_fetched   integer NOT NULL DEFAULT 0,
    records_received bigint NOT NULL DEFAULT 0,
    dataset_version_id bigint REFERENCES dataset_versions,
    code_version    text,
    error_class     text,                                       -- 'transient' | 'permanent'
    error_message   text,
    started_at      timestamptz,
    finished_at     timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (window_end >= window_start)
);
CREATE INDEX ix_ingestion_runs_job_created ON ingestion_runs (job_id, created_at DESC);
CREATE INDEX ix_ingestion_runs_failed ON ingestion_runs (created_at DESC) WHERE status IN ('failed', 'partial');
-- At most one active run per job and window: concurrency guard for duplicate-ingestion prevention.
CREATE UNIQUE INDEX ux_ingestion_runs_active
    ON ingestion_runs (job_id, window_start, window_end) WHERE status IN ('queued', 'running');

CREATE TABLE raw_files (                                        -- immutable raw layer manifest
    raw_file_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          bigint NOT NULL REFERENCES ingestion_runs,
    dataset_id      smallint NOT NULL REFERENCES datasets,
    object_uri      text NOT NULL UNIQUE,                       -- s3://pdd-raw/ogd_india/…/page-00001.json.gz
    request_url     text NOT NULL,                              -- API key redacted
    request_params  jsonb NOT NULL,
    http_status     smallint,
    file_format     text NOT NULL CHECK (file_format IN ('json', 'csv', 'parquet', 'xml')),
    compression     text,
    byte_size       bigint NOT NULL CHECK (byte_size >= 0),
    sha256          bytea NOT NULL,
    record_count    integer,
    retrieved_at    timestamptz NOT NULL,
    processing_status text NOT NULL DEFAULT 'pending'
                    CHECK (processing_status IN ('pending', 'processed', 'failed', 'duplicate')),
    UNIQUE (dataset_id, sha256)                                 -- identical payload stored once
);
CREATE INDEX ix_raw_files_run ON raw_files (run_id);

CREATE TABLE data_transformations (                             -- step-level lineage per run
    transformation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          bigint NOT NULL REFERENCES ingestion_runs,
    step            text NOT NULL,                              -- parse | validate | clean | dedupe | load | aggregate
    engine          text NOT NULL CHECK (engine IN ('pandas', 'pyspark', 'sql', 'databricks')),
    input_uris      text[] NOT NULL,
    output_uris     text[] NOT NULL,
    rows_in         bigint,
    rows_out        bigint,
    code_version    text NOT NULL,
    params          jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at      timestamptz NOT NULL,
    finished_at     timestamptz
);
CREATE INDEX ix_data_transformations_run ON data_transformations (run_id);

CREATE TABLE data_quality_reports (
    report_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id            bigint NOT NULL UNIQUE REFERENCES ingestion_runs,
    records_received  bigint NOT NULL,
    records_accepted  bigint NOT NULL,
    records_corrected bigint NOT NULL,                          -- normalisation changed a value
    records_flagged   bigint NOT NULL,                          -- kept with quality flags
    records_rejected  bigint NOT NULL,
    duplicates_exact  bigint NOT NULL,
    duplicates_conflicting bigint NOT NULL,
    rule_counts       jsonb NOT NULL,                           -- {"price_non_positive": 12, …}
    rejected_uri      text,                                     -- Parquet of rejected rows + reasons
    new_provisional_entities jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (records_received >= records_accepted + records_rejected)
);

-- Fact table: one row per (arrival_date, market, commodity, variety, grade).
-- Range-partitioned by year on arrival_date: date filters prune partitions,
-- old years can be detached/archived, and index sizes per partition stay small.
CREATE TABLE market_prices (
    price_id         bigint GENERATED ALWAYS AS IDENTITY,
    arrival_date     date     NOT NULL,
    market_id        integer  NOT NULL REFERENCES markets,
    commodity_id     integer  NOT NULL REFERENCES commodities,
    variety_id       integer  NOT NULL REFERENCES varieties,
    grade_id         smallint NOT NULL REFERENCES grades,
    min_price        numeric(12,2) CHECK (min_price   > 0),
    max_price        numeric(12,2) CHECK (max_price   > 0),
    modal_price      numeric(12,2) CHECK (modal_price > 0),
    price_unit_id    smallint NOT NULL REFERENCES price_units,
    quality_flags    text[]   NOT NULL DEFAULT '{}',            -- e.g. {min_gt_modal, outlier_modal}
    record_hash      bytea    NOT NULL,                         -- sha256 of source values → change detection
    dataset_version_id bigint NOT NULL REFERENCES dataset_versions,
    raw_file_id      bigint   NOT NULL REFERENCES raw_files,
    first_seen_at    timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (price_id, arrival_date),
    CONSTRAINT ux_market_prices_natural_key
        UNIQUE (arrival_date, market_id, commodity_id, variety_id, grade_id),
    CONSTRAINT ck_market_prices_some_price
        CHECK (num_nonnulls(min_price, max_price, modal_price) > 0)
) PARTITION BY RANGE (arrival_date);

-- Main access path: one commodity, some markets, a date range. INCLUDE enables index-only scans.
CREATE INDEX ix_market_prices_commodity_market_date
    ON market_prices (commodity_id, market_id, arrival_date)
    INCLUDE (min_price, max_price, modal_price);
-- Region / "all markets for a commodity on a date" access path.
CREATE INDEX ix_market_prices_commodity_date ON market_prices (commodity_id, arrival_date);
CREATE INDEX ix_market_prices_version ON market_prices (dataset_version_id);

CREATE TABLE market_prices_default PARTITION OF market_prices DEFAULT;   -- safety net; monitored, should stay empty

-- Prior values when a source record is revised (same natural key, new hash).
CREATE TABLE market_price_revisions (
    revision_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    price_id         bigint NOT NULL,
    arrival_date     date   NOT NULL,
    old_min_price    numeric(12,2),
    old_max_price    numeric(12,2),
    old_modal_price  numeric(12,2),
    old_record_hash  bytea  NOT NULL,
    old_dataset_version_id bigint NOT NULL REFERENCES dataset_versions,
    superseded_by_version_id bigint NOT NULL REFERENCES dataset_versions,
    revised_at       timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (price_id, arrival_date) REFERENCES market_prices (price_id, arrival_date) ON DELETE CASCADE
);
CREATE INDEX ix_market_price_revisions_price ON market_price_revisions (price_id, arrival_date);

-- Staging table for bulk loads (COPY target). UNLOGGED: fast, rebuilt each run.
CREATE UNLOGGED TABLE stg_market_prices (
    run_id           bigint   NOT NULL,
    arrival_date     date     NOT NULL,
    market_id        integer  NOT NULL,
    commodity_id     integer  NOT NULL,
    variety_id       integer  NOT NULL,
    grade_id         smallint NOT NULL,
    min_price        numeric(12,2),
    max_price        numeric(12,2),
    modal_price      numeric(12,2),
    price_unit_id    smallint NOT NULL,
    quality_flags    text[]   NOT NULL DEFAULT '{}',
    record_hash      bytea    NOT NULL,
    raw_file_id      bigint   NOT NULL
);
CREATE INDEX ix_stg_market_prices_run ON stg_market_prices (run_id);

-- 6. Summaries (maintained incrementally by the pipeline for affected dates) --
-- Daily: collapse varieties/grades to one row per market-commodity-day.
CREATE TABLE daily_price_summaries (
    arrival_date     date    NOT NULL,
    market_id        integer NOT NULL REFERENCES markets,
    commodity_id     integer NOT NULL REFERENCES commodities,
    min_price        numeric(12,2),                              -- min of reported minimums
    max_price        numeric(12,2),                              -- max of reported maximums
    avg_modal_price  numeric(12,2),                              -- unweighted mean of variety modal prices
    median_modal_price numeric(12,2),
    variety_count    smallint NOT NULL,
    record_count     smallint NOT NULL,
    price_unit_id    smallint NOT NULL REFERENCES price_units,
    refreshed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (commodity_id, market_id, arrival_date)
);
CREATE INDEX ix_daily_summaries_commodity_date ON daily_price_summaries (commodity_id, arrival_date);

CREATE TABLE monthly_price_summaries (
    month_start      date    NOT NULL CHECK (extract(day FROM month_start) = 1),
    market_id        integer NOT NULL REFERENCES markets,
    commodity_id     integer NOT NULL REFERENCES commodities,
    min_price        numeric(12,2),
    max_price        numeric(12,2),
    avg_modal_price  numeric(12,2),
    median_modal_price numeric(12,2),
    stddev_modal_price numeric(12,2),
    reporting_days   smallint NOT NULL,                          -- days with any report: shows coverage
    price_unit_id    smallint NOT NULL REFERENCES price_units,
    refreshed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (commodity_id, market_id, month_start)
);

-- 7. Product features --------------------------------------------------
CREATE TABLE saved_dashboards (
    dashboard_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    name           text   NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description    text,
    layout         jsonb  NOT NULL DEFAULT '{}'::jsonb,         -- chart types, panel order
    is_favourite   boolean NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, name)
);

CREATE TABLE dashboard_filters (
    dashboard_filter_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dashboard_id   bigint NOT NULL REFERENCES saved_dashboards ON DELETE CASCADE,
    filter_type    text   NOT NULL
                   CHECK (filter_type IN ('commodity', 'state', 'district', 'market', 'variety',
                                          'date_range', 'relative_range', 'grain')),
    commodity_id   integer  REFERENCES commodities,
    state_id       smallint REFERENCES states,
    district_id    integer  REFERENCES districts,
    market_id      integer  REFERENCES markets,
    variety_id     integer  REFERENCES varieties,
    date_from      date,
    date_to        date,
    value_text     text,                                        -- 'last_90_days', 'week'
    position       smallint NOT NULL DEFAULT 0,
    CHECK (num_nonnulls(commodity_id, state_id, district_id, market_id, variety_id, date_from, value_text) >= 1),
    CHECK (date_to IS NULL OR date_from IS NULL OR date_to >= date_from)
);
CREATE INDEX ix_dashboard_filters_dashboard ON dashboard_filters (dashboard_id);

CREATE TABLE export_jobs (
    export_id      uuid PRIMARY KEY,
    user_id        bigint REFERENCES users ON DELETE SET NULL,  -- NULL for anonymous
    requester_ip_hash bytea,                                    -- for anonymous quotas; hashed, not stored raw
    format         text   NOT NULL CHECK (format IN ('csv', 'json', 'parquet')),
    filters        jsonb  NOT NULL,                             -- validated request
    dataset_version_id bigint REFERENCES dataset_versions,      -- snapshot exported
    status         text   NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued', 'running', 'ready', 'failed', 'expired')),
    row_count      bigint,
    byte_size      bigint,
    object_uri     text,
    error_message  text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    expires_at     timestamptz NOT NULL DEFAULT now() + interval '24 hours'
);
CREATE INDEX ix_export_jobs_user ON export_jobs (user_id, created_at DESC);
CREATE INDEX ix_export_jobs_expiry ON export_jobs (expires_at) WHERE status = 'ready';

CREATE TABLE statistical_analyses (
    analysis_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        bigint REFERENCES users ON DELETE SET NULL,
    analysis_type  text   NOT NULL
                   CHECK (analysis_type IN ('descriptive', 'correlation', 'hypothesis_test',
                                            'regression', 'optimisation')),
    parameters     jsonb  NOT NULL,
    dataset_version_id bigint REFERENCES dataset_versions,
    sample_size    integer,
    results        jsonb,                                       -- coefficients, p-values, CIs, metrics
    assumptions_checked jsonb,                                  -- normality, variance, independence notes
    limitations    text,
    duration_ms    integer,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_statistical_analyses_user ON statistical_analyses (user_id, created_at DESC);

CREATE TABLE experiment_configurations (
    experiment_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key            text   NOT NULL UNIQUE,                      -- 'compare_layout_v2'
    hypothesis     text   NOT NULL,                             -- written before launch
    primary_metric text   NOT NULL,
    secondary_metrics text[] NOT NULL DEFAULT '{}',
    variants       jsonb  NOT NULL,                             -- {"control": 0.5, "treatment": 0.5}
    min_detectable_effect numeric(6,4) NOT NULL,
    alpha          numeric(4,3) NOT NULL DEFAULT 0.05,
    power          numeric(4,3) NOT NULL DEFAULT 0.80,
    required_sample_per_variant integer NOT NULL,
    status         text NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'running', 'stopped', 'analysed')),
    started_at     timestamptz,
    stopped_at     timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE experiment_results (
    experiment_result_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_id  integer NOT NULL REFERENCES experiment_configurations,
    metric         text    NOT NULL,
    variant        text    NOT NULL,
    sample_size    integer NOT NULL,
    estimate       numeric,
    ci_low         numeric,
    ci_high        numeric,
    p_value        numeric,
    test_used      text    NOT NULL,
    analysed_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (experiment_id, metric, variant)
);

-- 8. Helper functions -------------------------------------------------
-- Name normalisation used by SQL lookups; the Python implementation must match (tested).
CREATE FUNCTION normalise_name(raw text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT nullif(upper(btrim(regexp_replace(regexp_replace(normalize(raw, NFKC), '[^[:alnum:][:space:]()/&-]', ' ', 'g'),
                                            '\s+', ' ', 'g'))), '')
$$;

-- Create the yearly partition for a date if missing (called before each load).
CREATE FUNCTION ensure_market_prices_partition(p_year integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    part_name text := format('market_prices_y%s', p_year);
BEGIN
    IF to_regclass(format('pdd.%I', part_name)) IS NULL THEN
        EXECUTE format(
            'CREATE TABLE pdd.%I PARTITION OF pdd.market_prices FOR VALUES FROM (%L) TO (%L)',
            part_name, make_date(p_year, 1, 1), make_date(p_year + 1, 1, 1));
    END IF;
END;
$$;

-- Idempotent merge of one run's staged rows into market_prices.
-- New key → insert. Same key, same hash → unchanged. Same key, new hash → revision row + update.
-- Runs in the caller's transaction so the load and the version publish commit together.
CREATE FUNCTION merge_staged_prices(p_run_id bigint, p_dataset_version_id bigint,
                                    OUT inserted bigint, OUT updated bigint, OUT unchanged bigint)
LANGUAGE plpgsql AS $$
DECLARE
    staged bigint;
    y integer;
BEGIN
    FOR y IN SELECT DISTINCT extract(year FROM arrival_date)::int FROM stg_market_prices WHERE run_id = p_run_id LOOP
        PERFORM ensure_market_prices_partition(y);
    END LOOP;

    SELECT count(*) INTO staged FROM stg_market_prices WHERE run_id = p_run_id;

    INSERT INTO market_price_revisions (price_id, arrival_date, old_min_price, old_max_price, old_modal_price,
                                        old_record_hash, old_dataset_version_id, superseded_by_version_id)
    SELECT mp.price_id, mp.arrival_date, mp.min_price, mp.max_price, mp.modal_price,
           mp.record_hash, mp.dataset_version_id, p_dataset_version_id
    FROM stg_market_prices s
    JOIN market_prices mp USING (arrival_date, market_id, commodity_id, variety_id, grade_id)
    WHERE s.run_id = p_run_id AND mp.record_hash <> s.record_hash;
    GET DIAGNOSTICS updated = ROW_COUNT;

    WITH upserted AS (
        INSERT INTO market_prices AS mp (arrival_date, market_id, commodity_id, variety_id, grade_id,
                                         min_price, max_price, modal_price, price_unit_id, quality_flags,
                                         record_hash, dataset_version_id, raw_file_id)
        SELECT arrival_date, market_id, commodity_id, variety_id, grade_id,
               min_price, max_price, modal_price, price_unit_id, quality_flags,
               record_hash, p_dataset_version_id, raw_file_id
        FROM stg_market_prices WHERE run_id = p_run_id
        ON CONFLICT ON CONSTRAINT ux_market_prices_natural_key DO UPDATE
            SET min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price,
                modal_price = EXCLUDED.modal_price, price_unit_id = EXCLUDED.price_unit_id,
                quality_flags = EXCLUDED.quality_flags, record_hash = EXCLUDED.record_hash,
                dataset_version_id = EXCLUDED.dataset_version_id, raw_file_id = EXCLUDED.raw_file_id,
                updated_at = now()
            WHERE mp.record_hash IS DISTINCT FROM EXCLUDED.record_hash
        RETURNING 1
    )
    -- The upsert returns inserted + changed rows. Changed rows = revisions written above.
    -- (The common `xmax = 0` trick is not available on partitioned tables.)
    SELECT count(*) - updated INTO inserted FROM upserted;

    unchanged := staged - inserted - updated;
    DELETE FROM stg_market_prices WHERE run_id = p_run_id;
END;
$$;

-- Recompute summaries only for (commodity, market, date) keys touched by a version.
CREATE FUNCTION refresh_summaries_for_version(p_dataset_version_id bigint) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    DROP TABLE IF EXISTS touched;
    CREATE TEMP TABLE touched ON COMMIT DROP AS
        SELECT DISTINCT commodity_id, market_id, arrival_date
        FROM market_prices WHERE dataset_version_id = p_dataset_version_id;

    INSERT INTO daily_price_summaries AS d (arrival_date, market_id, commodity_id, min_price, max_price,
                                            avg_modal_price, median_modal_price, variety_count,
                                            record_count, price_unit_id)
    SELECT mp.arrival_date, mp.market_id, mp.commodity_id,
           min(mp.min_price), max(mp.max_price),
           round(avg(mp.modal_price), 2),
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY mp.modal_price)::numeric, 2),
           count(DISTINCT mp.variety_id), count(*), min(mp.price_unit_id)
    FROM market_prices mp
    JOIN touched t USING (commodity_id, market_id, arrival_date)
    GROUP BY mp.arrival_date, mp.market_id, mp.commodity_id
    ON CONFLICT (commodity_id, market_id, arrival_date) DO UPDATE
        SET min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price,
            avg_modal_price = EXCLUDED.avg_modal_price, median_modal_price = EXCLUDED.median_modal_price,
            variety_count = EXCLUDED.variety_count, record_count = EXCLUDED.record_count,
            refreshed_at = now();

    INSERT INTO monthly_price_summaries AS m (month_start, market_id, commodity_id, min_price, max_price,
                                              avg_modal_price, median_modal_price, stddev_modal_price,
                                              reporting_days, price_unit_id)
    SELECT date_trunc('month', d.arrival_date)::date, d.market_id, d.commodity_id,
           min(d.min_price), max(d.max_price), round(avg(d.avg_modal_price), 2),
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY d.avg_modal_price)::numeric, 2),
           round(stddev_samp(d.avg_modal_price), 2),
           count(*), min(d.price_unit_id)
    FROM daily_price_summaries d
    JOIN (SELECT DISTINCT commodity_id, market_id, date_trunc('month', arrival_date)::date AS month_start
          FROM touched) tm
      ON tm.commodity_id = d.commodity_id AND tm.market_id = d.market_id
     AND d.arrival_date >= tm.month_start AND d.arrival_date < tm.month_start + interval '1 month'
    GROUP BY 1, 2, 3
    ON CONFLICT (commodity_id, market_id, month_start) DO UPDATE
        SET min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price,
            avg_modal_price = EXCLUDED.avg_modal_price, median_modal_price = EXCLUDED.median_modal_price,
            stddev_modal_price = EXCLUDED.stddev_modal_price, reporting_days = EXCLUDED.reporting_days,
            refreshed_at = now();
END;
$$;

-- Retention: expired exports, sessions, and users soft-deleted > 30 days ago.
-- Raw files and price facts are NOT purged by this function (lineage).
CREATE FUNCTION purge_expired_data() RETURNS jsonb
LANGUAGE plpgsql AS $$
DECLARE n_exports bigint; n_sessions bigint; n_users bigint;
BEGIN
    UPDATE export_jobs SET status = 'expired', object_uri = NULL
    WHERE status = 'ready' AND expires_at < now();
    GET DIAGNOSTICS n_exports = ROW_COUNT;
    DELETE FROM user_sessions WHERE expires_at < now() - interval '7 days';
    GET DIAGNOSTICS n_sessions = ROW_COUNT;
    DELETE FROM users WHERE deleted_at < now() - interval '30 days';
    GET DIAGNOSTICS n_users = ROW_COUNT;
    RETURN jsonb_build_object('exports_expired', n_exports, 'sessions_deleted', n_sessions,
                              'users_deleted', n_users);
END;
$$;

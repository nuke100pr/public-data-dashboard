-- Schema smoke test. Uses tiny SYNTHETIC rows (clearly fake markets) only to
-- exercise constraints and functions; never loaded into a real database.
-- Run with: databases/postgresql/tests/run_schema_tests.sh
\set ON_ERROR_STOP on
SET search_path = pdd, public;

BEGIN;
INSERT INTO states (name) VALUES ('TEST STATE');
INSERT INTO districts (state_id, name) SELECT state_id, 'TEST DISTRICT' FROM states WHERE name = 'TEST STATE';
INSERT INTO markets (district_id, name) SELECT district_id, m FROM districts, unnest(ARRAY['TEST MARKET A','TEST MARKET B']) m;
INSERT INTO commodities (name, category) VALUES ('Tomato', 'Vegetables');
INSERT INTO commodity_aliases (normalised_name, commodity_id, is_search_synonym)
SELECT a, commodity_id, a <> 'TOMATO' FROM commodities, unnest(ARRAY['TOMATO','TAMATAR']) a;
INSERT INTO varieties (commodity_id, name) SELECT commodity_id, 'Hybrid' FROM commodities WHERE name = 'Tomato';

INSERT INTO ingestion_runs (job_id, trigger, window_start, window_end, status)
SELECT job_id, 'manual', '2025-01-01', '2025-01-02', 'running' FROM ingestion_jobs WHERE name = 'ogd_daily_prices_incremental';
INSERT INTO dataset_versions (dataset_id, version_label, transform_code_version)
SELECT dataset_id, 'test-v1', 'testsha' FROM datasets WHERE code = 'agmarknet_daily_prices';
INSERT INTO raw_files (run_id, dataset_id, object_uri, request_url, request_params, http_status, file_format,
                       byte_size, sha256, record_count, retrieved_at)
SELECT 1, 1, 's3://pdd-raw/test/page-00001.json.gz', 'https://api.example/resource?api-key=REDACTED',
       '{}', 200, 'json', 10, sha256('x'), 3, now();
COMMIT;

-- Stage 3 rows (2 markets, 2 dates) and merge.
CREATE TEMP VIEW ids AS
SELECT (SELECT commodity_id FROM commodities WHERE name='Tomato') c,
       (SELECT variety_id FROM varieties LIMIT 1) v,
       (SELECT grade_id FROM grades WHERE name='Unspecified') g,
       (SELECT price_unit_id FROM price_units LIMIT 1) u,
       (SELECT market_id FROM markets WHERE name='TEST MARKET A') ma,
       (SELECT market_id FROM markets WHERE name='TEST MARKET B') mb;

INSERT INTO stg_market_prices (run_id, arrival_date, market_id, commodity_id, variety_id, grade_id,
                               min_price, max_price, modal_price, price_unit_id, record_hash, raw_file_id)
SELECT 1, d, m, c, v, g, mn, mx, md, u, sha256(convert_to(concat_ws('|', d, m, mn, mx, md), 'UTF8')), 1
FROM ids, (VALUES ('2025-01-01'::date, 1, 1000, 1400, 1200),
                  ('2025-01-02'::date, 1, 1100, 1500, 1300),
                  ('2025-01-01'::date, 2,  900, 1300, NULL)) t(d, which, mn, mx, md)
CROSS JOIN LATERAL (SELECT CASE which WHEN 1 THEN ma ELSE mb END m) mm;

DO $$
DECLARE r record;
BEGIN
    SELECT * INTO r FROM pdd.merge_staged_prices(1, 1);
    ASSERT r.inserted = 3 AND r.updated = 0 AND r.unchanged = 0, format('first merge: %s', r);
END $$;

-- Re-stage identical rows: idempotent → 0 inserted, 0 updated, 3 unchanged.
INSERT INTO stg_market_prices (run_id, arrival_date, market_id, commodity_id, variety_id, grade_id,
                               min_price, max_price, modal_price, price_unit_id, record_hash, raw_file_id)
SELECT 1, arrival_date, market_id, commodity_id, variety_id, grade_id, min_price, max_price, modal_price,
       price_unit_id, record_hash, raw_file_id FROM market_prices;
DO $$
DECLARE r record;
BEGIN
    SELECT * INTO r FROM pdd.merge_staged_prices(1, 1);
    ASSERT r.inserted = 0 AND r.updated = 0 AND r.unchanged = 3, format('re-merge not idempotent: %s', r);
    ASSERT (SELECT count(*) FROM pdd.market_prices) = 3, 'duplicate rows created';
END $$;

-- Source revises one record → 1 updated + 1 revision row with the old value.
INSERT INTO dataset_versions (dataset_id, version_label, transform_code_version) VALUES (1, 'test-v2', 'testsha');
INSERT INTO stg_market_prices (run_id, arrival_date, market_id, commodity_id, variety_id, grade_id,
                               min_price, max_price, modal_price, price_unit_id, record_hash, raw_file_id)
SELECT 1, arrival_date, market_id, commodity_id, variety_id, grade_id, min_price, max_price, 1250,
       price_unit_id, sha256('revised'), raw_file_id
FROM market_prices WHERE arrival_date = '2025-01-01' AND modal_price = 1200;
DO $$
DECLARE r record;
BEGIN
    SELECT * INTO r FROM pdd.merge_staged_prices(1, 2);
    ASSERT r.inserted = 0 AND r.updated = 1 AND r.unchanged = 0, format('revision merge: %s', r);
    ASSERT (SELECT old_modal_price FROM pdd.market_price_revisions) = 1200, 'revision lost old value';
    ASSERT (SELECT modal_price FROM pdd.market_prices WHERE dataset_version_id = 2) = 1250, 'update not applied';
END $$;

-- Integrity rules: zero price rejected; all-NULL prices rejected.
DO $$
BEGIN
    BEGIN
        INSERT INTO pdd.market_prices (arrival_date, market_id, commodity_id, variety_id, grade_id, modal_price,
                                       price_unit_id, record_hash, dataset_version_id, raw_file_id)
        VALUES ('2025-01-03', 1, 1, 1, 1, 0, 1, sha256('z'), 1, 1);
        RAISE EXCEPTION 'zero price was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pdd.market_prices (arrival_date, market_id, commodity_id, variety_id, grade_id,
                                       price_unit_id, record_hash, dataset_version_id, raw_file_id)
        VALUES ('2025-01-03', 1, 1, 1, 1, 1, sha256('n'), 1, 1);
        RAISE EXCEPTION 'row without any price was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;

-- Partition routing: rows went to the 2025 partition, default partition empty.
DO $$
BEGIN
    ASSERT (SELECT count(*) FROM pdd.market_prices_y2025) = 3, 'rows not in yearly partition';
    ASSERT (SELECT count(*) FROM pdd.market_prices_default) = 0, 'rows leaked to default partition';
END $$;

-- Summaries + MVs; NULL modal stays NULL (not zero) in summaries.
SELECT refresh_summaries_for_version(1);
SELECT refresh_summaries_for_version(2);
UPDATE dataset_versions SET status = 'published', published_at = now(),
       min_arrival_date = '2025-01-01', max_arrival_date = '2025-01-02' WHERE dataset_version_id = 2;
SELECT refresh_public_views();
SELECT refresh_public_views();   -- second call exercises CONCURRENTLY path
DO $$
BEGIN
    ASSERT (SELECT count(*) FROM pdd.daily_price_summaries) = 3, 'daily summaries';
    ASSERT (SELECT avg_modal_price FROM pdd.daily_price_summaries d JOIN pdd.markets m USING (market_id)
            WHERE m.name = 'TEST MARKET B') IS NULL, 'missing modal became non-NULL';
    ASSERT (SELECT last_reported_date FROM pdd.mv_latest_prices mv JOIN pdd.markets m USING (market_id)
            WHERE m.name = 'TEST MARKET A') = '2025-01-02', 'latest price MV';
    ASSERT (SELECT market_count FROM pdd.mv_state_monthly_prices) = 2, 'state monthly MV';
    ASSERT (SELECT last_reported_date FROM pdd.v_dataset_freshness) = '2025-01-02', 'freshness view';
END $$;

-- Search: partial and alias matches through pg_trgm.
DO $$
BEGIN
    ASSERT EXISTS (SELECT 1 FROM pdd.commodity_aliases WHERE normalised_name % 'TOMATOE'), 'trigram match';
    ASSERT pdd.normalise_name('  tomato,   hybrid. ') = 'TOMATO HYBRID', 'normalise_name';
END $$;

-- Planner uses partition pruning for a date-bounded history query.
EXPLAIN (COSTS OFF)
SELECT arrival_date, modal_price FROM market_prices
WHERE commodity_id = 1 AND market_id = 1 AND arrival_date BETWEEN '2025-01-01' AND '2025-01-31';

SELECT purge_expired_data();
\echo 'ALL SCHEMA SMOKE TESTS PASSED'

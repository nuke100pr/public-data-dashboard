-- =====================================================================
-- Least-privilege roles (NOLOGIN groups; deployment creates login users
-- that are members of these). Idempotent.
--   pdd_app      : API — read facts/reference, write user-owned tables
--   pdd_etl      : pipeline — load facts, lineage, summaries
--   pdd_readonly : Tableau, Trino, analysts — SELECT only
-- =====================================================================
SET search_path = pdd, public;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pdd_app')      THEN CREATE ROLE pdd_app NOLOGIN; END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pdd_etl')      THEN CREATE ROLE pdd_etl NOLOGIN; END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pdd_readonly') THEN CREATE ROLE pdd_readonly NOLOGIN; END IF;
END $$;

GRANT USAGE ON SCHEMA pdd TO pdd_app, pdd_etl, pdd_readonly;

-- Read-only: everything except user and session data.
GRANT SELECT ON ALL TABLES IN SCHEMA pdd TO pdd_readonly;
REVOKE SELECT ON users, user_sessions, export_jobs FROM pdd_readonly;

-- API
GRANT SELECT ON ALL TABLES IN SCHEMA pdd TO pdd_app;
GRANT INSERT, UPDATE, DELETE ON users, user_sessions, saved_dashboards, dashboard_filters,
      export_jobs, statistical_analyses, experiment_results TO pdd_app;
GRANT INSERT ON ingestion_runs TO pdd_app;                     -- admin "run now" queues a run
GRANT USAGE ON ALL SEQUENCES IN SCHEMA pdd TO pdd_app;

-- ETL
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA pdd TO pdd_etl;
GRANT DELETE ON stg_market_prices TO pdd_etl;
REVOKE INSERT, UPDATE ON users, user_sessions, saved_dashboards, dashboard_filters FROM pdd_etl;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA pdd TO pdd_etl;
GRANT CREATE ON SCHEMA pdd TO pdd_etl;                         -- new yearly partitions

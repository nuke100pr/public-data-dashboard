-- =====================================================================
-- 004: product experiment tracking + isolated schema for simulated data.
-- =====================================================================
SET search_path = pdd, public;

-- A/B experiment raw events. Visitors are identified by a random, cookie-held
-- id (no personal data). Assignment is deterministic: hash(experiment, visitor).
CREATE TABLE experiment_assignments (
    experiment_id  integer NOT NULL REFERENCES experiment_configurations,
    visitor_id     uuid    NOT NULL,
    variant        text    NOT NULL,
    assigned_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (experiment_id, visitor_id)
);

CREATE TABLE experiment_events (
    event_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_id  integer NOT NULL REFERENCES experiment_configurations,
    visitor_id     uuid    NOT NULL,
    event_type     text    NOT NULL
                   CHECK (event_type IN ('exposure', 'search_started', 'commodity_found',
                                         'filter_used', 'download')),
    value_ms       integer CHECK (value_ms >= 0),            -- e.g. time to find a commodity
    occurred_at    timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (experiment_id, visitor_id) REFERENCES experiment_assignments (experiment_id, visitor_id)
);
CREATE INDEX ix_experiment_events_exp ON experiment_events (experiment_id, event_type);

GRANT INSERT ON experiment_assignments, experiment_events TO pdd_app;
GRANT SELECT ON experiment_assignments, experiment_events TO pdd_app, pdd_readonly;

-- Everything produced from replayed / synthetic data lives here, never in pdd.*.
CREATE SCHEMA IF NOT EXISTS pdd_sim;
COMMENT ON SCHEMA pdd_sim IS 'SIMULATED data only (streaming replay, synthetic scale-ups). Never shown as real prices.';

CREATE TABLE pdd_sim.stream_weekly_prices (
    window_start   date    NOT NULL,
    window_end     date    NOT NULL,
    commodity_id   integer NOT NULL,
    state_id       smallint NOT NULL,
    avg_modal_price numeric(12,2),
    record_count   bigint  NOT NULL,
    is_simulated   boolean NOT NULL DEFAULT true CHECK (is_simulated),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (commodity_id, state_id, window_start)
);

CREATE TABLE pdd_sim.stream_batches (                         -- idempotent foreachBatch sink
    query_name     text   NOT NULL,
    batch_id       bigint NOT NULL,
    rows_written   bigint NOT NULL,
    committed_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (query_name, batch_id)
);

GRANT USAGE ON SCHEMA pdd_sim TO pdd_app, pdd_etl, pdd_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA pdd_sim TO pdd_app, pdd_readonly;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA pdd_sim TO pdd_etl;

-- Reference rows needed before the first ingestion. Idempotent.
SET search_path = pdd, public;

INSERT INTO data_sources (code, organisation, homepage_url, licence_name, licence_url, terms_notes)
VALUES ('ogd_india',
        'Open Government Data (OGD) Platform India — data generated through AGMARKNET, Ministry of Agriculture & Farmers Welfare',
        'https://data.gov.in',
        'Government Open Data License – India (GODL)',
        'https://data.gov.in/government-open-data-license-india',
        'Access through the official API with a registered key. Do not scrape agmarknet.gov.in pages. Attribute provider, source, licence and dataset URL.')
ON CONFLICT (code) DO NOTHING;

-- api_resource_id is deliberately NULL: set it from the data.gov.in dataset page and
-- record resource_verified_at only after `pdd-ingest probe` confirms fields and paging.
INSERT INTO datasets (source_id, code, title, description, original_url, api_resource_id,
                      publication_frequency, expected_lag_days, coverage_notes, limitations)
SELECT source_id, 'agmarknet_daily_prices',
       'Daily wholesale prices of agricultural commodities in Indian markets (mandis)',
       'Minimum, maximum and modal prices reported by markets, per commodity, variety and grade, per arrival date.',
       'https://www.data.gov.in/resource/variety-wise-daily-market-prices-data-commodity',
       NULL, 'daily', 3,
       'Coverage depends on which markets report each day; not every market reports every commodity daily.',
       'Government-reported wholesale prices for a reporting date — not live quotes or retail prices. '
       'Prices are in rupees per quintal as published. Missing reports are shown as missing, not zero. '
       'Market prices alone do not determine where to sell: transport, fees and quality matter.'
FROM data_sources WHERE code = 'ogd_india'
ON CONFLICT (code) DO NOTHING;

INSERT INTO price_units (code, label, kg_per_unit)
VALUES ('INR_PER_QUINTAL', '₹ per quintal (100 kg)', 100)
ON CONFLICT (code) DO NOTHING;

INSERT INTO grades (name) VALUES ('Unspecified') ON CONFLICT (name) DO NOTHING;

INSERT INTO ingestion_jobs (dataset_id, name, mode, schedule_cron, params)
SELECT dataset_id, 'ogd_daily_prices_incremental', 'incremental', '30 21 * * *',   -- 03:00 IST
       '{"page_size": 1000, "lookback_days": 7, "throttle_seconds": 1.0}'::jsonb
FROM datasets WHERE code = 'agmarknet_daily_prices'
ON CONFLICT (name) DO NOTHING;

INSERT INTO ingestion_jobs (dataset_id, name, mode, schedule_cron, params)
SELECT dataset_id, 'ogd_daily_prices_backfill', 'backfill', NULL,
       '{"page_size": 1000, "throttle_seconds": 1.0}'::jsonb
FROM datasets WHERE code = 'agmarknet_daily_prices'
ON CONFLICT (name) DO NOTHING;

INSERT INTO api_limit_policies (name, requests_per_minute, max_export_rows) VALUES
    ('anonymous', 60, 100000),
    ('registered', 300, 1000000),
    ('admin', 1000, NULL)
ON CONFLICT (name) DO NOTHING;

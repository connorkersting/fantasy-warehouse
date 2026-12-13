-- Grain: one row per pipeline run x fetched source x league x scoring period. Global sources have
-- league_key = 'global'. Only espn_transactions has a scoring period: upstream writes one row per period
-- it asks for (up to three per league per run, fantasy-football DECISIONS 227) and records the period only
-- in the message, "scoring period N: ...". Parsing it is the one step here beyond rename/cast, because the
-- grain cannot be stated without it (docs/health_log_grain.md). The expression must match the health_log
-- grain test in _sources.yml.
WITH source AS (
    SELECT * FROM {{ source('fantasy_football', 'health_log') }}
),

league_keys AS (
    SELECT
        upstream_key,
        league_key,
    FROM {{ source('warehouse_local', 'league_key_map') }}
),

renamed AS (
    SELECT
        run_id,
        slot AS run_slot,
        CAST(ts_utc AS TIMESTAMPTZ) AS fetched_at,
        source AS source_name,
        CASE WHEN s.league_key IS NULL THEN 'global' ELSE lk.league_key END AS league_key,
        CASE WHEN source = 'espn_transactions'
            THEN TRY_CAST(regexp_extract(message, '^scoring period ([0-9]+):', 1) AS INTEGER)
        END AS scoring_period,
        CAST(ok AS BOOLEAN) AS is_ok,
        CAST(http_status AS INTEGER) AS http_status,
        CAST(rows AS INTEGER) AS rows_fetched,
        CAST(rows_prev AS INTEGER) AS rows_previous,
        CAST(row_delta_pct AS DOUBLE) AS row_delta_pct,
        CAST(schema_ok AS BOOLEAN) AS is_schema_ok,
        level AS health_level,
        CAST(age_hours AS DOUBLE) AS upstream_age_hours,
        CAST(elapsed_s AS DOUBLE) AS elapsed_seconds,
        message,
    FROM source AS s
    LEFT JOIN league_keys AS lk
        ON s.league_key = lk.upstream_key
)

SELECT * FROM renamed

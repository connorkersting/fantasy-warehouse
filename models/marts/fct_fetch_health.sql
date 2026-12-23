-- Grain: one row per pipeline run x fetched source x league x scoring period ('global' for
-- league-independent sources; scoring_period is set only for espn_transactions).
-- fetch_date is the US Eastern date of the fetch, whatever the session time zone.
WITH fetch_log AS (
    SELECT * FROM {{ ref('stg_health__fetch_log') }}
)

SELECT
    run_id,
    source_name,
    league_key,
    scoring_period,
    run_slot,
    fetched_at,
    CAST(fetched_at AT TIME ZONE 'America/New_York' AS DATE) AS fetch_date,
    is_ok,
    is_schema_ok,
    health_level,
    http_status,
    rows_fetched,
    rows_previous,
    row_delta_pct,
    upstream_age_hours,
    elapsed_seconds,
FROM fetch_log

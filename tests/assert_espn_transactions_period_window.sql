-- espn_transactions writes, per run and league, either one "no NFL week" row with no period, or one row
-- per scoring period in this week and the two before it, clamped at 1 (fantasy-football R/pull.R,
-- espn_bid_history(); DECISIONS 227). So the periods of one run and league are 1 to 3 distinct, consecutive
-- integers; fewer than 3 only in weeks 1 and 2, where the clamp makes them {1} or {1, 2}; and a no-week row
-- never sits beside a period row. A failed fetch still writes its period's row, so no period goes missing. The grain test alone (run x source x league x
-- scoring_period) would accept a no-week row next to period rows, four periods, or a gap. Any of those
-- fails here: it means the upstream window changed, so look before widening this.
WITH transactions AS (
    SELECT
        run_id,
        league_key,
        scoring_period,
    FROM {{ ref('stg_health__fetch_log') }}
    WHERE source_name = 'espn_transactions'
),

windows AS (
    SELECT
        run_id,
        league_key,
        COUNT(*) AS n_rows,
        COUNT(scoring_period) AS n_with_period,
        COUNT(DISTINCT scoring_period) AS n_periods,
        MIN(scoring_period) AS first_period,
        MAX(scoring_period) AS last_period,
    FROM transactions
    GROUP BY run_id, league_key
)

SELECT
    run_id,
    league_key,
    n_rows,
    n_with_period,
    n_periods,
    first_period,
    last_period,
    CASE
        WHEN n_with_period = 0 AND n_rows > 1 THEN 'more than one row without a period'
        WHEN n_with_period < n_rows THEN 'row without a period beside period rows'
        WHEN n_periods > 3 THEN 'more than three periods'
        WHEN n_periods < n_rows THEN 'a period repeats'
        WHEN last_period - first_period + 1 <> n_periods THEN 'periods are not consecutive'
        WHEN first_period < 1 THEN 'period below 1'
        WHEN n_periods < 3 AND first_period <> 1 THEN 'short window that does not start at period 1'
    END AS failure_reason,
FROM windows
WHERE (n_with_period = 0 AND n_rows > 1)
    OR (n_with_period > 0 AND n_with_period < n_rows)
    OR n_periods > 3
    OR (n_with_period > 0 AND n_periods < n_rows)
    OR (n_with_period > 0 AND last_period - first_period + 1 <> n_periods)
    OR first_period < 1
    OR (n_with_period > 0 AND n_periods < 3 AND first_period <> 1)

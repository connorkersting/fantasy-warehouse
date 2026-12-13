-- The advice rollup must account for every lineup decision group by group (league x season x slot):
-- same groups both ways, same number of weeks, same net points against the platform on evaluable weeks.
WITH detail AS (
    SELECT
        league_key,
        season,
        snapshot_slot,
        COUNT(*) AS n,
        SUM(recommended_pts - platform_pts) FILTER (
            WHERE recommended_pts IS NOT NULL AND platform_pts IS NOT NULL AND hindsight_pts IS NOT NULL
        ) AS vs_platform_pts,
    FROM {{ ref('fct_lineup_outcome') }}
    GROUP BY ALL
),

rollup AS (
    SELECT
        league_key,
        season,
        snapshot_slot,
        n_weeks AS n,
        total_vs_platform_pts AS vs_platform_pts,
    FROM {{ ref('fct_advice_by_league_season') }}
)

SELECT
    COALESCE(d.league_key, r.league_key) AS league_key,
    COALESCE(d.season, r.season) AS season,
    COALESCE(d.snapshot_slot, r.snapshot_slot) AS snapshot_slot,
    d.n AS detail_rows,
    r.n AS rollup_rows,
FROM detail AS d
FULL OUTER JOIN rollup AS r
    ON d.league_key = r.league_key
    AND d.season = r.season
    AND d.snapshot_slot = r.snapshot_slot
WHERE d.n IS NULL
    OR r.n IS NULL
    OR d.n <> r.n
    OR ABS(COALESCE(d.vs_platform_pts, 0) - COALESCE(r.vs_platform_pts, 0)) > 1e-6

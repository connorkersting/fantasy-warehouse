-- The advice rollup must account for every lineup decision.
WITH detail AS (
    SELECT COUNT(*) AS n FROM {{ ref('fct_lineup_outcome') }}
),

agg AS (
    SELECT COALESCE(SUM(n_weeks), 0) AS n FROM {{ ref('fct_advice_by_league_season') }}
)

SELECT
    d.n AS detail_rows,
    a.n AS rollup_rows,
FROM detail AS d
CROSS JOIN agg AS a
WHERE d.n <> a.n

-- The by-source rollup must count exactly the scoreable rows of fct_projection_error.
WITH detail AS (
    SELECT COUNT(*) AS n
    FROM {{ ref('fct_projection_error') }}
    WHERE actual_pts IS NOT NULL
        AND projected_pts IS NOT NULL
),

agg AS (
    SELECT COALESCE(SUM(n_projections), 0) AS n
    FROM {{ ref('fct_projection_accuracy_by_source') }}
)

SELECT
    d.n AS detail_rows,
    a.n AS rollup_rows,
FROM detail AS d
CROSS JOIN agg AS a
WHERE d.n <> a.n

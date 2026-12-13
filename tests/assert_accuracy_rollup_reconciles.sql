-- The by-source rollup must match the scoreable rows of fct_projection_error group by group
-- (projection source x position): same groups both ways, same row count, same summed absolute error.
WITH detail AS (
    SELECT
        projection_source,
        position,
        COUNT(*) AS n,
        SUM(ABS(actual_pts - projected_pts)) AS sum_abs_error,
    FROM {{ ref('fct_projection_error') }}
    WHERE actual_pts IS NOT NULL
        AND projected_pts IS NOT NULL
    GROUP BY ALL
),

rollup AS (
    SELECT
        projection_source,
        position,
        n_projections AS n,
        mae_pts * n_projections AS sum_abs_error,
    FROM {{ ref('fct_projection_accuracy_by_source') }}
)

SELECT
    COALESCE(d.projection_source, r.projection_source) AS projection_source,
    COALESCE(d.position, r.position) AS position,
    d.n AS detail_rows,
    r.n AS rollup_rows,
    d.sum_abs_error AS detail_sum_abs_error,
    r.sum_abs_error AS rollup_sum_abs_error,
FROM detail AS d
FULL OUTER JOIN rollup AS r
    ON d.projection_source = r.projection_source
    AND d.position = r.position
WHERE d.n IS NULL
    OR r.n IS NULL
    OR d.n <> r.n
    OR ABS(d.sum_abs_error - r.sum_abs_error) > 1e-6

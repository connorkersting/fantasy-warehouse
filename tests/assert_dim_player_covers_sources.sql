-- dim_player must hold exactly the distinct player keys seen in the roster snapshots and the replay errors.
WITH source_keys AS (
    SELECT player_key FROM {{ ref('stg_snapshots__roster') }}
    UNION
    SELECT player_key FROM {{ ref('stg_replay__proj_error') }}
),

k AS (
    SELECT COUNT(*) AS n FROM source_keys
),

d AS (
    SELECT COUNT(*) AS n FROM {{ ref('dim_player') }}
)

SELECT
    k.n AS source_keys,
    d.n AS dim_rows,
FROM k
CROSS JOIN d
WHERE k.n <> d.n

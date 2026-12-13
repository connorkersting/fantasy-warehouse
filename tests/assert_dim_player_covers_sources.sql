-- dim_player must hold exactly the distinct player keys seen in the roster snapshots and the replay errors.
-- Compares key sets in both directions, so a swapped key fails even when the counts match.
WITH source_keys AS (
    SELECT player_key FROM {{ ref('stg_snapshots__roster') }}
    UNION
    SELECT player_key FROM {{ ref('stg_replay__proj_error') }}
),

dim_keys AS (
    SELECT player_key FROM {{ ref('dim_player') }}
),

missing_from_dim AS (
    SELECT player_key FROM source_keys
    EXCEPT
    SELECT player_key FROM dim_keys
),

not_in_sources AS (
    SELECT player_key FROM dim_keys
    EXCEPT
    SELECT player_key FROM source_keys
)

SELECT
    player_key,
    'in a source, missing from dim_player' AS failure_reason,
FROM missing_from_dim
UNION ALL
SELECT
    player_key,
    'in dim_player, not in any source' AS failure_reason,
FROM not_in_sources

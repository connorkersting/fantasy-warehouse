-- Grain: one row per league x season x week x snapshot slot x position x projection source.
WITH source AS (
    SELECT * FROM {{ source('fantasy_football', 'replay_rank_accuracy') }}
),

league_keys AS (
    SELECT
        upstream_key,
        league_key,
    FROM {{ source('warehouse_local', 'league_key_map') }}
),

renamed AS (
    SELECT
        CAST(season AS INTEGER) AS season,
        CAST(week AS INTEGER) AS week,
        lk.league_key,
        slot AS snapshot_slot,
        pos AS position,
        source AS projection_source,
        CAST(rho AS DOUBLE) AS spearman_rho,
        CAST(n AS INTEGER) AS n_players,
    FROM source AS s
    LEFT JOIN league_keys AS lk
        ON s.league = lk.upstream_key
)

SELECT * FROM renamed

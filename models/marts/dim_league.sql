-- Grain: one row per league. From the leagues seed (keys, platform and enabled flag mirror fantasy-football
-- config/leagues.yml; league names are neutral labels, not the real names).
WITH leagues AS (
    SELECT * FROM {{ ref('leagues') }}
)

SELECT
    league_key,
    league_name,
    platform,
    is_enabled,
FROM leagues

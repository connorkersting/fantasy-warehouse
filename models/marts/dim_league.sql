-- Grain: one row per league. From the leagues seed: neutral keys (league_a, ...) and neutral labels, not
-- the real names. Platform and enabled flag mirror fantasy-football config/leagues.yml. Staging maps each
-- upstream key to its neutral key through the local, git-ignored league_key_map source.
WITH leagues AS (
    SELECT * FROM {{ ref('leagues') }}
)

SELECT
    league_key,
    league_name,
    platform,
    is_enabled,
FROM leagues

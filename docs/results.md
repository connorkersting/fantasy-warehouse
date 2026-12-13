# Results: data through week 10 of 2026

Generated 2026-12-13 by `scripts/readme_results.py` from the built warehouse. Aggregates only: no league, player or ranking rows.

Build: `dbt build` finished 2026-12-13T07:49:51Z, 143 nodes (pass 128, success 15).

## Projection accuracy

`fct_projection_accuracy_by_source`: 1,227 projections with a finished game, up to three sources for each of 430 league x slot x player-weeks (359 distinct player-weeks: a player can appear in more than one league or slot). MAE is per projection. Sources cover different rows (CBS has no K or DST), so this table is not a head-to-head; the next one is.

| Source | Projections | MAE (pts) | Mean error (pts) |
|---|---|---|---|
| ESPN | 428 | 5.79 | -0.54 |
| Consensus | 430 | 5.83 | -0.53 |
| CBS | 369 | 6.20 | -0.34 |

Head-to-head: only the league x slot x player-weeks that all three sources projected, so every source is scored on the same rows:

| Source | Projections | MAE (pts) |
|---|---|---|
| ESPN | 367 | 6.04 |
| Consensus | 367 | 6.06 |
| CBS | 367 | 6.17 |

Naive baseline (the player's average actual points in his earlier weeks of the same league and season that appear in this data), on the projections where that history exists:

| Source | Projections with a baseline | Source MAE | Naive MAE, same rows |
|---|---|---|---|
| ESPN | 325 | 5.92 | 6.92 |
| Consensus | 327 | 5.96 | 6.94 |
| CBS | 290 | 6.30 | 7.32 |

Full position table (MAE, pts):

| Position | ESPN | Consensus | CBS |
|---|---|---|---|
| DST | 4.01 | 4.01 | n/a |
| K | 4.45 | 4.45 | n/a |
| QB | 7.09 | 6.95 | 6.86 |
| RB | 5.67 | 5.65 | 5.67 |
| TE | 5.91 | 6.12 | 6.51 |
| WR | 6.24 | 6.36 | 6.56 |

Projections per source and position: 29 to 158.

## Ranking accuracy

`fct_source_rank_accuracy` (ranking sources, a separate enum from the projection sources): mean Spearman rho over the league x slot x position-weeks that have one.

| Ranking source | Mean rho | Rows | Rows with a rho |
|---|---|---|---|
| espn | 0.41 | 184 | 61 |
| ecr | 0.41 | 184 | 61 |
| blend | 0.39 | 184 | 61 |
| cbs | 0.36 | 184 | 61 |

## Lineup advice vs the platform

`fct_advice_by_league_season`: 31 replayed decisions, 31 evaluable. Beat the platform's lineup 2, tied 26, trailed 3. Points: +32.70 in league-slots that gained, -42.00 in those that lost, net -9.30.

Hindsight capture (recommended points / best possible lineup's points): 88.5% pooled, 86% to 96% across the 7 league x slot groups. The platform's own lineups captured 88.8% pooled.

Groups with a non-zero net (league x slot, league not named): early slot, 9 weeks, +32.7 pts (active league); startsit slot, 1 week, -10.5 pts (disbanded league); early slot, 9 weeks, -31.5 pts (active league).

## Pipeline health

`fct_fetch_health`: 6,708 fetches in 201 runs, 2026-09-09 to 2026-11-25 (about 18 runs a week across 11 run slots). 89.0% green (5,973), 10.9% yellow (734), 0.0% red (1).

## Weeks 1-4 of 2026 only (compare with the 2026-10-11 snapshot's published numbers)

553 projections (160 player-weeks), ESPN MAE 5.59, 13 evaluable decisions, hindsight capture 86% to 96%.

## Mart row counts

Compare after a rebuild. For a stricter local check, run with `--checksums` before and after a second `dbt build`; checksums are printed, never committed, because they fingerprint private rows.

| Mart | Rows |
|---|---|
| dim_player | 85 |
| fct_lineup_outcome | 31 |
| fct_advice_by_league_season | 7 |
| fct_projection_error | 1,227 |
| fct_projection_accuracy_by_source | 16 |
| fct_source_rank_accuracy | 736 |
| fct_fetch_health | 6,708 |

# fantasy-warehouse

A tested DuckDB + dbt warehouse over the outputs of a scheduled fantasy-football assistant, answering two
questions the assistant's own reports can't: **which projection source is actually most accurate**, and
**does the assistant's lineup advice beat the platform's default lineup**.

## Problem

The upstream project (fantasy-football, a private R pipeline on a GitHub Actions schedule, 3 active leagues
plus one that disbanded, ~11 runs a week) writes its results as hundreds of CSV and JSON files: decision snapshots, replayed lineups scored after
the games, projection errors, rank accuracy, and a fetch health log. Each run overwrites `latest.*` files, so
there was no queryable history, no cross-week accuracy view, and no check that the files keep the shape the
code expects. Schema contracts existed for only one of its sources.

## Approach

- **Read in place, never copy.** dbt-duckdb reads the CSVs straight from the upstream repo through
  `read_csv` sources (`FANTASY_FOOTBALL_DIR`). The upstream data includes private league payloads and licensed
  rankings, so none of it is committed here.
- **Layers:** 5 `stg_` views (rename and cast only, grain stated in each file), then 2 `dim_` and 6 `fct_`
  tables. Two of the facts are aggregates that answer the questions above.
- **Data-quality rules, enforced in the build:**
  - Every model declares its grain and tests it (unique + not_null). Marts also test every foreign key
    (`relationships`) and every enum column (`accepted_values`).
  - **Enforced dbt contracts** pin each mart's output columns and types.
  - **Source schema contract:** every upstream column, type and position is pinned in
    `contracts/source_columns.csv` (72 rows across 5 sources: 67 upstream columns plus the `filename`
    column DuckDB adds to each). Each source has its own
    `matches_source_contract` test (`macros/source_contract.sql`), so a failure skips exactly that source's
    descendants in `dbt build`. It fails on a new, dropped or retyped column, **and on any single file whose
    header differs** (the weekly files are unioned by name, which would otherwise fill a dropped column with
    NULLs). Each failing row names the source, the column, what was expected and what arrived; a per-file header
    failure also names the file.
  - **Reconciliation:** `audit_reconciliation` (incremental, unique key = invocation x table,
    `full_refresh: false` so history survives `--full-refresh`) logs source vs mart row counts and a summed
    measure on every run. A test requires a balanced row for all four marts **from the current invocation**,
    so run it through `dbt build`.
  - **Derived metrics, checked upstream:** accuracy metrics compute error as actual − projected, and a test
    checks that the upstream error column agrees.
  - **Freshness** on the health log (warn after 26 h, error after 72 h; the pipeline runs daily). Run
    `dbt source freshness` separately: `dbt build` doesn't run it.
- **Idempotent:** marts are full rebuilds; the only incremental model has a real `unique_key`.

## Results (data through week 4 of 2026, snapshot 2026-10-11)

No data is committed here, so these numbers can't be reproduced from this repo alone. On 2026-10-15 I rebuilt
the warehouse against the upstream repo as it stood at the snapshot: `dbt build` passed 137 of 137 nodes, and
the accuracy table, the 13 replayed decisions and the 86-96% capture range below came out identical.

`dbt build` on the 2026-10-11 snapshot: **137 nodes, all pass**. Rerun on the same data: byte-identical marts.

**Guard rails, tested by breaking a copy of the data on purpose:**
- A new column in the health log failed that source's contract
  (`health_log.new_col: expected none, arrived VARCHAR, new column`) and skipped the health models, while
  unaffected sources still built.
- Dropping `recommended_pts` from one weekly lineup file (`w2_lineups.csv`) was caught only by the per-file
  header check, which named the file. The combined read would have loaded that week's points as NULL.
- A duplicated lineup row failed the source grain test.
- `--full-refresh` kept the reconciliation history; a standalone `dbt test` of the reconciliation fails by
  design (no rows for that invocation).

An adversarial review (OpenAI Codex) of the first version found that a single contract test with several
parents didn't block each source's descendants; reproduced, then fixed with per-source tests. The review's
10 findings and their fixes are listed in the "Fix adversarial-review findings" commit message.

**Projection accuracy** (`fct_projection_accuracy_by_source`, 553 player-weeks with finished games):

| Source | Projections | MAE (pts) | Mean error (pts) |
|---|---|---|---|
| ESPN | 192 | **5.59** | -0.61 |
| Consensus blend | 193 | 5.69 | -0.71 |
| CBS | 168 | 6.02 | -0.66 |

ESPN is the most accurate source overall and at WR and TE, but **CBS is best at QB and RB** (QB MAE 7.58 vs
ESPN 8.23). Every source over-projects on average (negative mean error). For *ranking* players, the blend
is best (mean Spearman rho 0.58, vs ECR 0.54, ESPN 0.53 and CBS 0.49; 26 position-weeks each).

**Lineup advice vs the platform** (`fct_advice_by_league_season`): across 13 replayed decisions the
recommended lineup **never beat** the platform's default lineup. It tied in 11 and trailed in 2
(-19.4 pts in one league over 3 early-slot weeks, -10.5 in one week of a disbanded league). It captured 86–96%
of the hindsight-optimal points. That's a useful negative result: so far the advice adds no measurable edge
over the platform default, which points work at the projections rather than the optimizer.

**Pipeline health** (`fct_fetch_health`, 2,865 fetches): 92.3% green, 7.6% yellow, 1 red.

## Limits

- Small samples: 4 weeks, 13 lineup decisions, 12–73 projections per position. Treat the accuracy ranking as
  provisional, especially at QB, K and DST.
- `.json.gz` and `.rds` caches (league payloads, nflverse tables) aren't modeled yet; this version covers
  the CSV outputs.
- Upstream types are auto-detected by DuckDB. If a column is all-missing in a future week, its detected type
  can change and trip the contract test: that's intended (look, then re-pin deliberately).

## Run it

The upstream fantasy-football repo is private (it holds league payloads and licensed rankings), so the build
only runs on my machine. What's here to read is the models, tests, contracts and macros. With access, it needs
[uv](https://docs.astral.sh/uv/) and a checkout of fantasy-football next to this repo (or set
`FANTASY_FOOTBALL_DIR`).

```bash
uv sync
uv run dbt build                  # seeds, sources tests, models, contracts, reconciliation
uv run dbt source freshness       # health-log freshness
uv run python scripts/profile_sources.py    # grain and enum profile of the sources
uv run python scripts/pin_source_schema.py  # re-pin the source contract (deliberately, after review)
```

The warehouse file is `fantasy.duckdb` (git-ignored; override with `FANTASY_WAREHOUSE_DB`). The build also
needs `league_keys.local.csv` (git-ignored; override with `FANTASY_LEAGUE_KEY_MAP`), which maps each upstream
league key to a neutral key; `league_keys.example.csv` shows the shape.

## Decisions

- **A separate repo that only reads**, rather than changes inside the live pipeline mid-season: nothing here
  can break the weekly reports.
- **A local generic grain test** (`macros/unique_combination_of_columns.sql`) instead of the dbt_utils
  package: one fewer dependency.
- **The contract test reads `DESCRIBE` on the live source** instead of pinning types in `read_csv`: explicit
  column lists in `read_csv` map by position, so a renamed column would load silently into the wrong field.
- **One contract test per source, reading the contract file directly** (not a seed via `ref()`): in
  `dbt build`, a failing test only blocks nodes that descend from all of its parents, so one shared test
  over five sources and a seed blocked nothing.
- **Ranking and projection sources are separate enums** (`espn, cbs, blend, ecr, fp` vs
  `espn, cbs, consensus`). The accepted-values test caught that on the first build.
- **DuckDB pinned below 2.0** until dbt-duckdb supports it.
- **Neutral league keys, with the map kept off GitHub.** The upstream league keys hint at the real league
  names, so staging maps them to `league_a`.. through a local, git-ignored CSV read like any other source.
  A key missing from the map arrives as NULL and fails `not_null`; a duplicated map row fails `unique` and
  skips everything downstream, so nothing fans out. Keeping the map in the seed would have published the
  upstream keys anyway. Older commits still hold them; rewriting public history was not worth a force-push.

## Who built what

Claude Code wrote the models, macros, tests and scripts on 2026-10-11, and Codex reviewed that first version.
I didn't hand-write the SQL. My part was the two questions and the rules the build has to enforce, which come
from data-quality standards I wrote for all my projects: a declared grain on every model, a pinned source
contract that fails loudly on drift, and reconciliation logged on every run. `CLAUDE.md` holds the standing
instructions the agent works under.

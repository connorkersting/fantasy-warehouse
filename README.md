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

## Results (data through week 10 of 2026, snapshot 2026-12-07)

No data is committed here, so these numbers can't be reproduced from this repo alone. They come from
`dbt build` on 2026-12-07 against the upstream repo as of its last commit (2026-11-25): **139 nodes, all
pass**. As a consistency check, the same queries limited to weeks 1–4 reproduce the earlier snapshot
(2026-10-11) exactly: 553 player-weeks, ESPN MAE 5.59, 13 replayed decisions, 86–96% capture.

The earlier snapshot was also rebuilt on 2026-10-15 (137 of 137 nodes passed), and a rerun on the same data
gave byte-identical marts.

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

**Projection accuracy** (`fct_projection_accuracy_by_source`, 1,227 player-weeks with finished games):

| Source | Projections | MAE (pts) | Mean error (pts) |
|---|---|---|---|
| ESPN | 428 | **5.79** | -0.54 |
| Consensus blend | 430 | 5.83 | -0.53 |
| CBS | 369 | 6.20 | -0.34 |

ESPN is still the most accurate source overall and at WR and TE, and **CBS is still best at QB** (MAE 6.86
vs ESPN 7.09). At RB, where CBS led after 4 weeks, the three sources are now within 0.02 points. Every source
over-projects on average (negative mean error). For *ranking* players, the blend led after 4 weeks, but over
10 weeks ESPN and ECR lead (mean Spearman rho 0.41 each, blend 0.39, CBS 0.36; 184 league-slot-position-weeks
each). The early lead didn't hold.

**Lineup advice vs the platform** (`fct_advice_by_league_season`): across 31 replayed decisions the
recommended lineup tied the platform's default lineup 26 times, beat it twice and trailed 3 times. The wins
were both in one league (+32.7 pts over 9 early-slot weeks). The losses were in another league (-31.5 over 9
early-slot weeks) and in one week of a disbanded league (-10.5). Net: -9.3 pts. It captured 86–96% of the
hindsight-optimal points. Still a useful negative result: the advice adds no measurable edge over the
platform default, which points work at the projections rather than the optimizer.

**Pipeline health** (`fct_fetch_health`, 6,708 fetches through 2026-11-25): 89.0% green, 10.9% yellow, 1 red.

## Limits

- Small samples: 10 weeks, 31 lineup decisions, 29–158 projections per source and position. Treat the
  accuracy ranking as provisional, especially at QB, K and DST, and note that the ranking leader already
  changed once between week 4 and week 10.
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

The warehouse file is `fantasy.duckdb` (git-ignored; override with `FANTASY_WAREHOUSE_DB`).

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

## Who built what

Claude Code wrote the models, macros, tests and scripts on 2026-10-11, and Codex reviewed that first version.
I didn't hand-write the SQL. My part was the two questions and the rules the build has to enforce, which come
from data-quality standards I wrote for all my projects: a declared grain on every model, a pinned source
contract that fails loudly on drift, and reconciliation logged on every run. `CLAUDE.md` holds the standing
instructions the agent works under.

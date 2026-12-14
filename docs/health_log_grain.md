# health_log grain: why the uniqueness test failed, and the fix

Investigated 2026-12-04 against the local fantasy-football checkout (last upstream commit 2026-11-25,
health log through 2026-11-25 00:23 EST). Nothing from the league payloads is reproduced here: counts
are aggregates, and the league is not named.

## Symptom

`source_unique_combination_of_columns_fantasy_football_health_log_run_id__source__league_key` returned
104 failing groups on every `dbt build` since late November (baseline on main, 2026-12-04:
PASS=116 ERROR=1 SKIP=20). The 20 skips were the whole health lineage (`stg_health__fetch_log`,
`fct_fetch_health`, the audit model and their tests), so `fct_fetch_health` had stopped refreshing.

## What the duplicates are

| Check | Result |
|---|---|
| Health log rows / runs | 6,708 rows, 201 runs (2026-09-09 to 2026-11-25) |
| Failing groups / rows in them | 104 groups, 312 rows, every group exactly 3 rows |
| Sources and leagues involved | one source, `espn_transactions`, one league |
| When | every run from `20261012-231404-mnf` (first one) to `20261125-002102-waivers_delta` (last one); no run since 2026-10-12 23:14 EST is without it |
| Rows identical on every column | 0 (none are copy duplicates) |
| Columns that differ within a group | `message`, `rows`, `rows_prev`, `row_delta_pct`, `elapsed_s` in all 104; `ts_utc` in 57 (by about a second) |
| Columns identical within a group | `slot`, `ok`, `http_status`, `content_type`, `schema_ok`, `level`, `upstream_ts`, `age_hours`, `session_hash` |
| Message shape | all 312 match `scoring period N: M transactions`, three consecutive periods per run (e.g. 5, 6, 7) |

So each group is one fetch of three different scoring periods, not a repeated write.

## Upstream code path (read-only)

- `fantasy-football/R/pull.R`, `espn_bid_history()`: for a league that bids, asks for this week and the
  two before it (`periods <- unique(pmax(wk[1] - c(2L, 1L, 0L), 1L))`), calls
  `fetch_espn_transactions()` once per period, and binds one health row per period.
- `fantasy-football/R/espn_client.R`, `fetch_espn_transactions()`: writes
  `health_row(run_id, slot, "espn_transactions", league$key, ...)` with the period only in `message`
  (`sprintf("scoring period %s", scoring_period)`). The failure branch keeps the same prefix
  (`scoring period N: <error>; no bids from this week, ...`).
- The one exception: when there is no NFL week, `espn_bid_history()` writes a single row with
  message `no NFL week to ask for, so no bids this run` and no period.
- Upstream `DECISIONS.md` 226 and 227 (2026-10-12) chose this on purpose: "Up to three health rows per
  league now carry `espn_transactions`".

## Which side is wrong

**The warehouse's declared grain.** The upstream behavior is deliberate and documented, and each row is
a distinct fetch. The warehouse grain `run x source x league` was written before `espn_transactions`
existed (2026-10-12) and does not describe it. Treating the rows as duplicates and dropping two of
three would throw away real fetch records (and break the row and sum reconciliation against the source).

The upstream is not blameless, though: the period that distinguishes the rows is only in free text.

## Fix in this repo (merged 2026-12-07, PR #8)

The grain becomes `run x source x league x scoring_period`:

- `stg_health__fetch_log.scoring_period`: parsed from `message` with
  `^scoring period ([0-9]+):` **only when `source = 'espn_transactions'`**, NULL for every other
  source. Restricting it to that source keeps the original grain strict for every other source: if
  another source ever writes several rows per run, the test still fails.
- The source grain test, the staging grain test and the `fct_fetch_health` grain test all add the
  period. `fct_fetch_health` gains a `scoring_period integer` column (contract enforced).
- New staging test: `scoring_period` is `not_null` on `espn_transactions` rows, except the one exact
  upstream no-week message. A NULL message is not exempt. If upstream changes the
  `scoring period N:` prefix, the parse returns NULL and this fails loudly. A change after the prefix
  still parses and is not caught, and does not need to be: only the period is read from the text.
- New singular test `tests/assert_espn_transactions_period_window.sql`: per run and league, the
  periods are 3 distinct consecutive integers, or {1} or {1, 2} in weeks 1 and 2 (the clamp at 1),
  or there is a single no-week row with no period. The key alone would accept a no-week row beside
  period rows, four periods, a gap, or a short window like {5, 6}, all of which the old test rejected
  and upstream cannot produce. If the upstream window changes, this fails first.
- A NULL period still groups as one value, so two no-week rows in one run, or two rows for the same
  period, still fail the grain test.

Checked on synthetic rows (no upstream data), 26 cases. Pass: a three-period run, periods {1, 2, 3},
the week 1 and 2 clamps, one no-week row, two leagues in one run. Fail: the same period twice, two
no-week rows, a no-week row beside a period row, four periods, a gap, short windows {5, 6} and {5},
period 0, a duplicated non-transactions source
with a period-like message, a duplicated global source, an upper-cased source name, a reworded
message, a NULL message, and a near-miss no-week message.

Results: `dbt build` on the branch gave PASS=139 WARN=0 ERROR=0 SKIP=0 (baseline PASS=116 ERROR=1
SKIP=20; 139 = 137 + the parse test + the window test). The reconciliation for `fct_fetch_health`
balanced on rows and on the `rows_fetched` sum.

Code review: Codex (read-only, effort high, code only) on the first commit found two should-fix gaps,
both accepted: the parse test's exemption skipped NULL messages and any text starting "no NFL week",
and the new key accepted impossible period sets. Both are fixed above. A re-review confirmed both
fixes and found that short windows not starting at 1 still passed, and that this doc overstated
message-drift detection; both are fixed too.

The PR was held for review before merging because it changes a declared grain and edits a source test
and a mart contract.

## Proposed upstream fix (for the fantasy-football repo; not done from here)

1. **Add a `scoring_period` column to the health log** (NA for sources without one) and fill it in
   `fetch_espn_transactions()` and the no-week branch of `espn_bid_history()`. Then the warehouse can
   drop the message parse and key on the column. That is a new upstream column, so the warehouse
   source contract fails first by design; re-pin it deliberately in its own commit, then switch the
   tests from the expression to the column.
2. **Key `rows_prev` by period.** `cache_rows_prev()` (`R/state.R`) reads one
   `latest.meta.json` per source and league, and each period's fetch overwrites it. So within a run,
   period k's `rows_prev` is period k-1's count, and the first period's is the previous run's last
   period (true for 312 of 312 `espn_transactions` rows, ordered by run and period).
   `row_delta_pct` on these rows compares different weeks and means nothing. It does not
   affect `level` (the drop thresholds are `Inf` for this source), but anyone reading
   `fct_fetch_health.row_delta_pct` for `espn_transactions` would be misled. Either key the cache meta
   by period or write `rows_prev = NA` for this source.

## Left out of this fix, done since

- `README.md` results: the `fct_fetch_health` count was refreshed in PR #11 (2026-12-07). The README
  now carries the 2026-12-13 snapshot.
- `league_key` naming: PR #12 (2026-12-13) maps the upstream keys to neutral ones. The reasons are in
  the README's Decisions section.

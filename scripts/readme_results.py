"""Print the README's results numbers as Markdown, from the built warehouse. Aggregates only, read-only.

    uv run dbt build
    uv run python scripts/readme_results.py --out docs/results.md

Default warehouse: FANTASY_WAREHOUSE_DB, else fantasy.duckdb in the repo root. The build summary comes from
target/run_results.json, so run this right after `dbt build`. Every number in the README's "Results" section
comes from this output; no row-level, league or player data is printed, so the output can be committed.
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
# Projection sources (fct_projection_error) and ranking sources (fct_source_rank_accuracy) are separate enums.
LABELS = {"espn": "ESPN", "consensus": "Consensus", "cbs": "CBS"}
EARLY_WEEKS = 4  # the 2026-10-11 snapshot covered weeks 1-4
FRESHNESS_LIMIT_HOURS = 72  # same as error_after for health_log in models/staging/_sources.yml
MARTS = ["dim_league", "dim_player", "fct_lineup_outcome", "fct_advice_by_league_season", "fct_projection_error",
         "fct_projection_accuracy_by_source", "fct_source_rank_accuracy", "fct_fetch_health"]

# Naive baseline: predict a player's points as his average actual points in earlier weeks of the same league
# and season (actual points differ by league scoring, so the history is per league). Scored only on rows
# where that history exists, and each source is compared with the baseline on exactly the same rows.
NAIVE_SQL = """
WITH scoreable AS (
    SELECT league_key, season, week, player_key, projection_source, projected_pts, actual_pts
    FROM fct_projection_error
    WHERE actual_pts IS NOT NULL AND projected_pts IS NOT NULL
),
player_week AS (
    SELECT league_key, season, week, player_key, COUNT(DISTINCT actual_pts) AS n_actuals, MIN(actual_pts) AS actual_pts
    FROM scoreable
    GROUP BY ALL
),
naive AS (
    SELECT cur.league_key, cur.season, cur.week, cur.player_key, AVG(prev.actual_pts) AS naive_pts
    FROM player_week AS cur
    INNER JOIN player_week AS prev
        ON prev.league_key = cur.league_key
        AND prev.player_key = cur.player_key
        AND prev.season = cur.season
        AND prev.week < cur.week
    GROUP BY ALL
)
SELECT
    s.projection_source,
    COUNT(*) AS n,
    AVG(ABS(s.actual_pts - s.projected_pts)) AS source_mae,
    AVG(ABS(s.actual_pts - n.naive_pts)) AS naive_mae,
    (SELECT MAX(n_actuals) FROM player_week) AS max_actuals_per_player_week,
FROM scoreable AS s
INNER JOIN naive AS n USING (league_key, season, week, player_key)
GROUP BY s.projection_source
ORDER BY source_mae
"""


# Head-to-head: only the league x season x week x slot x player rows that every projection source scored.
COMMON_SQL = """
WITH scoreable AS (
    SELECT league_key, season, week, snapshot_slot, player_key, projection_source, projected_pts, actual_pts
    FROM fct_projection_error
    WHERE actual_pts IS NOT NULL AND projected_pts IS NOT NULL
),
all_sources AS (
    SELECT league_key, season, week, snapshot_slot, player_key
    FROM scoreable
    GROUP BY ALL
    HAVING COUNT(DISTINCT projection_source) = (SELECT COUNT(DISTINCT projection_source) FROM scoreable)
)
SELECT s.projection_source, COUNT(*) AS n, AVG(ABS(s.actual_pts - s.projected_pts)) AS mae
FROM scoreable AS s
INNER JOIN all_sources USING (league_key, season, week, snapshot_slot, player_key)
GROUP BY s.projection_source
ORDER BY mae
"""


# Weeks behind the published numbers, per replay fact: only rows that can be scored count, because a week whose
# rows have no actual points yet adds nothing to the results. Each fact is loaded from its own files upstream.
WEEKS_SQL = """
WITH scored AS (
    SELECT 'lineups' AS fact, season, week FROM fct_lineup_outcome
    WHERE recommended_pts IS NOT NULL AND platform_pts IS NOT NULL AND hindsight_pts IS NOT NULL
    UNION ALL
    SELECT 'projections', season, week FROM fct_projection_error
    WHERE actual_pts IS NOT NULL AND projected_pts IS NOT NULL
    UNION ALL
    SELECT 'rankings', season, week FROM fct_source_rank_accuracy
    WHERE spearman_rho IS NOT NULL
)
SELECT fact, season, MIN(week), MAX(week), COUNT(DISTINCT week)
FROM scored
WHERE season = (SELECT MAX(season) FROM scored)
GROUP BY fact, season
"""


def fmt(x: float | None) -> str:
    """Two decimals, or n/a for a NULL aggregate (for example a source whose every rho is missing)."""
    return "n/a" if x is None else f"{x:.2f}"


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def league_weeks(con: duckdb.DuckDBPyConnection) -> str:
    """How many separate league-weeks the evaluable decisions cover: two slots of one week are two decisions."""
    n_eval, n_league_weeks = con.sql("""
        SELECT COUNT(*), COUNT(DISTINCT (league_key, season, week))
        FROM fct_lineup_outcome
        WHERE recommended_pts IS NOT NULL AND platform_pts IS NOT NULL AND hindsight_pts IS NOT NULL
    """).fetchone()
    return (f"The {n_eval} evaluable decisions cover {n_league_weeks} separate league-weeks: a league-week replayed "
            "at two snapshot slots counts as two decisions, and those two are not independent.")


def moved_groups(con: duckdb.DuckDBPyConnection) -> str:
    """League x slot groups that gained or lost, with their wins and losses, without the league key."""
    moved = con.sql("""
        SELECT a.snapshot_slot, a.n_weeks_evaluable, a.total_vs_platform_pts, l.is_enabled,
               a.n_weeks_beat_platform, a.n_weeks_trailed_platform
        FROM fct_advice_by_league_season AS a
        INNER JOIN dim_league AS l USING (league_key)
        WHERE a.total_vs_platform_pts <> 0
        ORDER BY a.total_vs_platform_pts DESC
    """).fetchall()
    return ("Groups with a non-zero net (league x slot, league not named): "
            + "; ".join(f"{slot} slot, {n} week{'' if n == 1 else 's'}, {pts:+.1f} pts, beat {beat}, trailed {trailed} "
                        f"({'active' if on else 'disbanded'} league)"
                        for slot, n, pts, on, beat, trailed in moved) + ".")


def lineup_flags(con: duckdb.DuckDBPyConnection) -> str:
    """How many evaluable decisions rest on an incomplete or illegal lineup, and the net points without them.

    "Evaluable" only means the three point totals are known. Upstream still writes a total when a player has
    no actual score, so the counts are the only sign of it. A NULL count is flagged: unknown is not clean.
    """
    n_eval, flagged, missing, platform_missing, illegal, unknown, net, net_clean = con.sql("""
        WITH evaluable AS (
            SELECT
                n_missing, n_platform_missing, n_illegal,
                recommended_pts - platform_pts AS vs_platform,
                n_missing IS NULL OR n_platform_missing IS NULL OR n_illegal IS NULL AS has_unknown_count,
                COALESCE(n_missing, 1) > 0 OR COALESCE(n_platform_missing, 1) > 0
                    OR COALESCE(n_illegal, 1) > 0 AS is_flagged,
            FROM fct_lineup_outcome
            WHERE recommended_pts IS NOT NULL AND platform_pts IS NOT NULL AND hindsight_pts IS NOT NULL
        )
        SELECT
            COUNT(*), COUNT_IF(is_flagged), COUNT_IF(n_missing > 0), COUNT_IF(n_platform_missing > 0),
            COUNT_IF(n_illegal > 0), COUNT_IF(has_unknown_count),
            SUM(vs_platform), SUM(vs_platform) FILTER (WHERE NOT is_flagged),
        FROM evaluable
    """).fetchone()
    return (f"Lineup completeness: of the {n_eval} evaluable decisions, {flagged} had a player with no score, an illegal "
            f"slot or an unknown count (no score on the roster {missing}, no score among the platform's starters "
            f"{platform_missing}, illegal slots {illegal}, unknown count {unknown}; one decision can be in more than "
            f"one). Net points without those {flagged}: {fmt(net_clean)} (all evaluable: {fmt(net)}).")


def build_summary() -> str:
    """One line on the last dbt invocation, from target/run_results.json."""
    path = REPO / "target" / "run_results.json"
    if not path.exists():
        return "Build: no target/run_results.json found (run `uv run dbt build` first)."
    run = json.loads(path.read_text(encoding="utf-8"))
    which = run.get("args", {}).get("which", "?")
    statuses = Counter(r["status"] for r in run["results"])
    detail = ", ".join(f"{k} {v}" for k, v in sorted(statuses.items()))
    warning = "" if which == "build" else " WARNING: the last invocation was not `dbt build`."
    return (f"Build: `dbt {which}` finished {run['metadata']['generated_at'][:19]}Z, "
            f"{len(run['results'])} nodes ({detail}).{warning}")


def data_age(con: duckdb.DuckDBPyConnection) -> str:
    """How old the newest upstream fetch in the warehouse is, with a warning past the source's freshness limit."""
    latest, hours = con.sql("""
        SELECT strftime(MAX(fetched_at) AT TIME ZONE 'UTC', '%Y-%m-%d %H:%M'),
               (epoch(now()) - epoch(MAX(fetched_at))) / 3600
        FROM fct_fetch_health
    """).fetchone()
    if latest is None:
        return "Data: WARNING: no upstream fetch is logged in `fct_fetch_health`, so the age of the data is unknown."
    warning = "" if hours <= FRESHNESS_LIMIT_HOURS else (
        f" WARNING: older than the {FRESHNESS_LIMIT_HOURS} h freshness limit; the fantasy-football checkout "
        "needs a pull and this warehouse a rebuild before publishing.")
    return f"Data: latest upstream fetch {latest} UTC, {hours / 24:.1f} days before this file was written.{warning}"


def week_coverage(con: duckdb.DuckDBPyConnection) -> tuple[str, str]:
    """The title, and one line with the weeks each replay fact covers in the latest season.

    The title names a week only when all three facts end there: README.md copies it as "data through week N".
    """
    rows = {fact: (season, lo, hi, n) for fact, season, lo, hi, n in con.sql(WEEKS_SQL).fetchall()}
    if not rows:
        return "Results: no scored weeks", "Weeks covered: WARNING: no replay fact has a scored row."
    season = next(iter(rows.values()))[0]
    ranges = [rows[fact][1:] if fact in rows else None for fact in ("lineups", "projections", "rankings")]
    parts = [f"{fact} " + ("none" if r is None else f"{r[0]} to {r[1]} ({r[2]} distinct)")
             for fact, r in zip(("lineups", "projections", "rankings"), ranges)]
    line = f"Weeks covered in {season}, scored rows only: " + ", ".join(parts) + "."
    if len(set(ranges)) > 1:
        line += " WARNING: the three do not cover the same weeks; look for a missing replay file before publishing."
    if len({r and r[1] for r in ranges}) > 1:
        return f"Results: {season}, tables end at different weeks (see Weeks covered)", line
    return f"Results: data through week {ranges[0][1]} of {season}", line


def render(con: duckdb.DuckDBPyConnection) -> list[str]:
    out: list[str] = []
    latest = con.sql("SELECT season FROM fct_lineup_outcome ORDER BY season DESC LIMIT 1").fetchone()
    if latest is None:
        raise SystemExit("fct_lineup_outcome is empty: run `uv run dbt build` first")
    season = latest[0]
    title, weeks_line = week_coverage(con)
    out += [f"# {title}", "",
            (f"Generated {date.today().isoformat()} by `scripts/readme_results.py` from the built warehouse. "
            "Aggregates only: no league, player or ranking rows."), "", build_summary(), "", data_age(con), "",
            weeks_line, ""]

    # Projection accuracy, pooled over positions (weighted by projections).
    by_source = con.sql("""
        SELECT
            projection_source,
            SUM(n_projections) AS n,
            SUM(mae_pts * n_projections) / SUM(n_projections) AS mae,
            SUM(mean_error_pts * n_projections) / SUM(n_projections) AS mean_error,
        FROM fct_projection_accuracy_by_source
        GROUP BY projection_source
        ORDER BY mae
    """).fetchall()
    total = sum(r[1] for r in by_source)
    pw, lspw = con.sql("""
        SELECT COUNT(DISTINCT (player_key, season, week)),
               COUNT(DISTINCT (league_key, season, week, snapshot_slot, player_key))
        FROM fct_projection_error WHERE actual_pts IS NOT NULL AND projected_pts IS NOT NULL
    """).fetchone()
    out += ["## Projection accuracy", "",
            (f"`fct_projection_accuracy_by_source`: {total:,} projections with a finished game, up to three "
             f"sources for each of {lspw:,} league x slot x player-weeks ({pw:,} distinct player-weeks: a player "
             "can appear in more than one league or slot). MAE is per projection. Sources cover different rows "
             "(CBS has no K or DST), so this table is not a head-to-head; the next one is."), "",
            "| Source | Projections | MAE (pts) | Mean error (pts) |", "|---|---|---|---|"]
    out += [f"| {LABELS.get(s, s)} | {n:,} | {fmt(m)} | {fmt(e)} |" for s, n, m, e in by_source]

    common = con.sql(COMMON_SQL).fetchall()
    out += ["", ("Head-to-head: only the league x slot x player-weeks that all three sources projected, so every "
                 "source is scored on the same rows:"), "",
            "| Source | Projections | MAE (pts) |", "|---|---|---|"]
    out += [f"| {LABELS.get(s, s)} | {n:,} | {fmt(m)} |" for s, n, m in common]

    naive = con.sql(NAIVE_SQL).fetchall()
    if naive and naive[0][4] > 1:
        raise SystemExit("actual points differ within one league x player-week: the naive baseline is ambiguous")
    out += ["", ("Naive baseline (the player's average actual points in his earlier weeks of the same league and "
                 "season that appear in this data), on the projections where that history exists:"), "",
            "| Source | Projections with a baseline | Source MAE | Naive MAE, same rows |", "|---|---|---|---|"]
    out += [f"| {LABELS.get(s, s)} | {n:,} | {fmt(sm)} | {fmt(nm)} |" for s, n, sm, nm, _ in naive]

    sizes = con.sql("SELECT MIN(n_projections), MAX(n_projections) FROM fct_projection_accuracy_by_source").fetchone()
    out += [
            "", "Full position table (MAE, pts):", "", "| Position | " + " | ".join(LABELS.get(s, s) for s, *_ in by_source) + " |",
            "|---" * (len(by_source) + 1) + "|"]
    grid = {(p, s): m for p, s, m in con.sql(
        "SELECT position, projection_source, mae_pts FROM fct_projection_accuracy_by_source").fetchall()}
    for p in sorted({p for p, _ in grid}):
        out.append(f"| {p} | " + " | ".join(fmt(grid.get((p, s))) for s, *_ in by_source) + " |")
    out += ["", f"Projections per source and position: {sizes[0]} to {sizes[1]}.", ""]

    # Ranking accuracy.
    ranks = con.sql("""
        SELECT projection_source, AVG(spearman_rho) AS rho, COUNT(*) AS n_rows, COUNT(spearman_rho) AS n_rho
        FROM fct_source_rank_accuracy
        GROUP BY projection_source
        ORDER BY rho DESC NULLS LAST
    """).fetchall()
    out += ["## Ranking accuracy", "",
            ("`fct_source_rank_accuracy` (ranking sources, a separate enum from the projection sources): mean "
            "Spearman rho over the league x slot x position-weeks that have one."), "",
            "| Ranking source | Mean rho | Rows | Rows with a rho |", "|---|---|---|---|"]
    out += [f"| {s} | {fmt(r)} | {n} | {k} |" for s, r, n, k in ranks]
    out += [""]

    # Lineup advice.
    n, n_eval, beat, trailed, gain, loss, rec, plat, hind = con.sql("""
        SELECT
            SUM(n_weeks), SUM(n_weeks_evaluable), SUM(n_weeks_beat_platform), SUM(n_weeks_trailed_platform),
            SUM(total_vs_platform_pts) FILTER (WHERE total_vs_platform_pts > 0),
            SUM(total_vs_platform_pts) FILTER (WHERE total_vs_platform_pts < 0),
            SUM(total_recommended_pts), SUM(total_platform_pts), SUM(total_hindsight_pts),
        FROM fct_advice_by_league_season
    """).fetchone()
    lo, hi, groups = con.sql("""
        SELECT MIN(hindsight_capture_rate), MAX(hindsight_capture_rate), COUNT(*) FROM fct_advice_by_league_season
    """).fetchone()
    out += ["## Lineup advice vs the platform", "",
            (f"`fct_advice_by_league_season`: {n} replayed decisions, {n_eval} evaluable. "
            f"Beat the platform's lineup {beat}, tied {n_eval - beat - trailed}, trailed {trailed}. "
            f"Points: +{fmt(gain or 0)} in league-slots that gained, {fmt(loss or 0)} in those that lost, "
            f"net {fmt((rec or 0) - (plat or 0))}."), "", league_weeks(con), "",
            (f"Hindsight capture (recommended points / best possible lineup's points): {pct(rec / hind)} pooled, "
            f"{lo:.0%} to {hi:.0%} across the {groups} league x slot groups. The platform's own lineups "
            f"captured {pct(plat / hind)} pooled."), "", lineup_flags(con), ""]
    out += [moved_groups(con), ""]

    # Pipeline health.
    health = con.sql("SELECT health_level, COUNT(*) FROM fct_fetch_health GROUP BY 1 ORDER BY 2 DESC").fetchall()
    fetches = sum(c for _, c in health)
    runs, first, last, slots = con.sql("""
        SELECT COUNT(DISTINCT run_id), MIN(fetch_date), MAX(fetch_date), COUNT(DISTINCT run_slot)
        FROM fct_fetch_health
    """).fetchone()
    weeks = ((last - first).days + 1) / 7
    out += ["## Pipeline health", "",
            f"`fct_fetch_health`: {fetches:,} fetches in {runs} runs, {first} to {last} "
            f"(about {runs / weeks:.0f} runs a week across {slots} run slots). "
            + ", ".join(f"{pct(c / fetches)} {lvl} ({c:,})" for lvl, c in health) + ".", ""]

    # Consistency check against the first snapshot (weeks 1-4).
    e_n, e_pw, e_espn = con.sql(f"""
        SELECT COUNT(*), COUNT(DISTINCT (player_key, season, week)),
               AVG(ABS(actual_pts - projected_pts)) FILTER (WHERE projection_source = 'espn')
        FROM fct_projection_error
        WHERE actual_pts IS NOT NULL AND projected_pts IS NOT NULL AND season = {season} AND week <= {EARLY_WEEKS}
    """).fetchone()
    e_dec, e_lo, e_hi = con.sql(f"""
        WITH g AS (
            SELECT league_key, snapshot_slot, SUM(recommended_pts) / NULLIF(SUM(hindsight_pts), 0) AS capture,
                   COUNT(*) AS n
            FROM fct_lineup_outcome
            WHERE season = {season} AND week <= {EARLY_WEEKS}
                AND recommended_pts IS NOT NULL AND platform_pts IS NOT NULL AND hindsight_pts IS NOT NULL
            GROUP BY ALL
        )
        SELECT SUM(n), MIN(capture), MAX(capture) FROM g
    """).fetchone()
    out += [f"## Weeks 1-{EARLY_WEEKS} of {season} only (compare with the 2026-10-11 snapshot's published numbers)", "",
            (f"{e_n} projections ({e_pw} player-weeks), ESPN MAE {fmt(e_espn)}, {e_dec} evaluable decisions, "
             f"hindsight capture {e_lo:.0%} to {e_hi:.0%}."), ""]

    out += ["## Mart row counts", "",
            ("Compare after a rebuild. For a stricter local check, run with `--checksums` before and after a "
             "second `dbt build`; checksums are printed, never committed, because they fingerprint private rows."),
            "", "| Mart | Rows |", "|---|---|"]
    out += [f"| {mart} | {con.sql(f'SELECT COUNT(*) FROM {mart}').fetchone()[0]:,} |" for mart in MARTS]
    out.append("")
    return out


def checksums(con: duckdb.DuckDBPyConnection) -> list[str]:
    """MD5 of each mart's rows in sorted text form, for comparing two builds locally. Never commit the output."""
    lines = []
    for mart in MARTS:
        rows, digest = con.sql(f"""
            SELECT COUNT(*), md5(COALESCE(string_agg(t::VARCHAR, '|' ORDER BY t::VARCHAR), '')) FROM {mart} AS t
        """).fetchone()
        lines.append(f"{mart} {rows} {digest}")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("warehouse", nargs="?", default=os.environ.get("FANTASY_WAREHOUSE_DB", "fantasy.duckdb"))
    ap.add_argument("--out", help="write the Markdown here instead of stdout")
    ap.add_argument("--checksums", action="store_true",
                    help="print a checksum per mart to stdout (local rebuild check; never commit it)")
    args = ap.parse_args()
    path = Path(args.warehouse)
    if not path.is_absolute():
        path = REPO / path  # profiles.yml resolves a relative path from the project directory
    if not path.exists():
        print(f"warehouse file not found: {path}", file=sys.stderr)
        return 1
    with duckdb.connect(str(path), read_only=True) as con:
        con.execute("SET TimeZone='UTC'")  # checksums hash fetched_at as text, which depends on the session zone
        if args.checksums:
            print("\n".join(checksums(con)))
            return 0
        text = "\n".join(render(con)).rstrip() + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

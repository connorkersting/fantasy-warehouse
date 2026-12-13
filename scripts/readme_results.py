"""Print the README's results numbers as Markdown, from the built warehouse. Aggregates only, read-only.

    uv run python scripts/readme_results.py [path-to-warehouse.duckdb]

Default path: FANTASY_WAREHOUSE_DB, else fantasy.duckdb in the repo root. Run it after `uv run dbt build`
and paste the numbers into the README's "Results" and "Limits" sections, with the new week and date.
"""
import os
import sys
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
LABELS = {"espn": "ESPN", "consensus": "Consensus blend", "cbs": "CBS"}


def fmt(x: float | None) -> str:
    """Two decimals, or n/a for a NULL aggregate (for example a source whose every rho is missing)."""
    return "n/a" if x is None else f"{x:.2f}"


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("FANTASY_WAREHOUSE_DB", REPO / "fantasy.duckdb"))
    if not path.is_absolute():
        path = REPO / path  # profiles.yml resolves a relative path from the project directory
    if not path.exists():
        print(f"warehouse file not found: {path}", file=sys.stderr)
        return 1
    con = duckdb.connect(str(path), read_only=True)

    latest = con.sql("SELECT season, week FROM fct_lineup_outcome ORDER BY season DESC, week DESC LIMIT 1").fetchone()
    if latest is None:
        print("fct_lineup_outcome is empty: run `uv run dbt build` first", file=sys.stderr)
        return 1
    print(f"Data through week {latest[1]} of {latest[0]}.\n")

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
    print(f"**Projection accuracy** (`fct_projection_accuracy_by_source`, {total} player-weeks with finished games):\n")
    print("| Source | Projections | MAE (pts) | Mean error (pts) |")
    print("|---|---|---|---|")
    for source, n, mae, mean_error in by_source:
        print(f"| {LABELS.get(source, source)} | {n} | {fmt(mae)} | {fmt(mean_error)} |")

    best = con.sql("""
        SELECT position, projection_source, n_projections, mae_pts
        FROM fct_projection_accuracy_by_source
        QUALIFY ROW_NUMBER() OVER (PARTITION BY position ORDER BY mae_pts, projection_source) = 1
        ORDER BY position
    """).fetchall()
    print("\nBest source by position (lowest MAE): "
          + ", ".join(f"{pos} {LABELS.get(src, src)} ({fmt(mae)}, n={n})" for pos, src, n, mae in best) + ".")

    ranks = con.sql("""
        SELECT projection_source, AVG(spearman_rho) AS rho, COUNT(spearman_rho) AS n
        FROM fct_source_rank_accuracy
        GROUP BY projection_source
        ORDER BY rho DESC
    """).fetchall()
    print("\nRanking accuracy (mean Spearman rho, position-weeks with a rho): "
          + ", ".join(f"{src} {fmt(rho)} (n={n})" for src, rho, n in ranks) + ".")

    advice = con.sql("""
        SELECT
            SUM(n_weeks), SUM(n_weeks_evaluable), SUM(n_weeks_beat_platform), SUM(n_weeks_trailed_platform),
            MIN(hindsight_capture_rate), MAX(hindsight_capture_rate),
        FROM fct_advice_by_league_season
    """).fetchone()
    n, n_eval, beat, trailed, lo, hi = advice
    tied = n_eval - beat - trailed
    capture = f"{lo:.0%} to {hi:.0%}" if lo is not None else "n/a"
    print(f"\n**Lineup advice vs the platform** (`fct_advice_by_league_season`): {n} replayed decisions, "
          f"{n_eval} evaluable. Beat {beat}, tied {tied}, trailed {trailed}. Hindsight capture {capture}.")

    health = con.sql("""
        SELECT health_level, COUNT(*) FROM fct_fetch_health GROUP BY health_level ORDER BY health_level
    """).fetchall()
    fetches = sum(c for _, c in health)
    print(f"\n**Pipeline health** (`fct_fetch_health`, {fetches:,} fetches): "
          + ", ".join(f"{c / fetches:.1%} {lvl} ({c})" for lvl, c in health) + ".")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

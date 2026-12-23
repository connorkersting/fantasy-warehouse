"""The results file says how many league-weeks the decisions cover, each moved group's wins, and every mart's rows.

After the fixture `dbt build` (the first test is skipped for any warehouse but `ci.duckdb`):
    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import readme_results  # noqa: E402

FIXTURE_DB = REPO / "ci.duckdb"
IS_FIXTURE_BUILD = os.environ.get("FANTASY_WAREHOUSE_DB") == "ci.duckdb" and FIXTURE_DB.exists()


class LineupCounts(unittest.TestCase):
    @unittest.skipUnless(IS_FIXTURE_BUILD, "needs the fixture build (FANTASY_WAREHOUSE_DB=ci.duckdb)")
    def test_results_on_the_fixtures(self):
        run = subprocess.run([sys.executable, "scripts/readme_results.py", "ci.duckdb"], cwd=REPO,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        # The w1 early row has no platform total, so the 4 evaluable rows are 4 different league-weeks.
        self.assertIn("The 4 evaluable decisions cover 4 separate league-weeks", run.stdout)
        self.assertIn("startsit slot, 2 weeks, +3.5 pts, beat 1, trailed 1 (active league)", run.stdout)
        self.assertIn("startsit slot, 2 weeks, -3.5 pts, beat 0, trailed 1 (active league)", run.stdout)
        self.assertIn("| dim_league | ", run.stdout)

    def test_two_slots_of_one_league_week_count_once(self):
        with duckdb.connect() as con:
            con.execute("""
                CREATE TABLE fct_lineup_outcome AS
                SELECT * FROM (VALUES
                    ('one', 2026, 1, 'early', 10.0, 8.0, 12.0),
                    ('one', 2026, 1, 'startsit', 9.0, 8.0, 12.0),
                    ('two', 2026, 1, 'startsit', 9.0, 8.0, 12.0),
                    ('two', 2026, 2, 'startsit', 9.0, NULL, 12.0)
                ) AS t (league_key, season, week, snapshot_slot, recommended_pts, platform_pts, hindsight_pts)
            """)
            self.assertIn("The 3 evaluable decisions cover 2 separate league-weeks", readme_results.league_weeks(con))

    def test_every_mart_is_listed_once(self):
        models = sorted(path.stem for path in (REPO / "models" / "marts").glob("*.sql"))
        self.assertEqual(sorted(readme_results.MARTS), models)


if __name__ == "__main__":
    unittest.main()

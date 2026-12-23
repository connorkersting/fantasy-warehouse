"""The results title names a week only when lineups, projections and rankings all reach it.

After the fixture `dbt build` (tests that need it are skipped for any warehouse but `ci.duckdb`):
    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
FIXTURE_DB = REPO / "ci.duckdb"
IS_FIXTURE_BUILD = os.environ.get("FANTASY_WAREHOUSE_DB") == "ci.duckdb" and FIXTURE_DB.exists()


@unittest.skipUnless(IS_FIXTURE_BUILD, "needs the fixture build (FANTASY_WAREHOUSE_DB=ci.duckdb)")
class WeekCoverage(unittest.TestCase):
    def results(self, *changes: str) -> tuple[str, str]:
        """Title and Weeks line of the script's output on a copy of the fixture warehouse, after the changes."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "copy.duckdb"
            shutil.copyfile(FIXTURE_DB, db)
            with duckdb.connect(str(db)) as con:
                for sql in changes:
                    con.execute(sql)
            run = subprocess.run([sys.executable, "scripts/readme_results.py", str(db)], cwd=REPO,
                                 capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        return lines[0], next((x for x in lines if x.startswith("Weeks covered")), "no Weeks line")

    def test_same_weeks(self):
        title, weeks = self.results()
        self.assertEqual(title, "# Results: data through week 2 of 2026")
        self.assertIn("lineups 1 to 2 (2 distinct), projections 1 to 2 (2 distinct), rankings 1 to 2 (2 distinct).", weeks)
        self.assertNotIn("WARNING", weeks)

    def test_projections_stop_a_week_early(self):
        title, weeks = self.results("DELETE FROM fct_projection_error WHERE week = 2")
        self.assertNotIn("through week", title)
        self.assertIn("projections 1 to 1 (1 distinct)", weeks)
        self.assertIn("WARNING", weeks)

    def test_rankings_stop_a_week_early(self):
        title, weeks = self.results("DELETE FROM fct_source_rank_accuracy WHERE week = 2")
        self.assertNotIn("through week", title)
        self.assertIn("WARNING", weeks)

    def test_week_without_actual_points_does_not_count(self):
        title, _ = self.results("UPDATE fct_projection_error SET actual_pts = NULL WHERE week = 2")
        self.assertNotIn("through week", title)

    def test_gap_before_the_last_week_warns_but_keeps_the_title(self):
        title, weeks = self.results("DELETE FROM fct_source_rank_accuracy WHERE week = 1")
        self.assertEqual(title, "# Results: data through week 2 of 2026")
        self.assertIn("rankings 2 to 2 (1 distinct)", weeks)
        self.assertIn("WARNING", weeks)

    def test_fact_without_rows_in_the_latest_season(self):
        title, weeks = self.results("UPDATE fct_projection_error SET season = 2027, week = 1")
        self.assertNotIn("through week", title)
        self.assertIn("Weeks covered in 2027", weeks)
        self.assertIn("lineups none", weeks)


if __name__ == "__main__":
    unittest.main()

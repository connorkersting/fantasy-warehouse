"""The results file says how many evaluable lineup decisions had an unscored player or an illegal slot.

Runs on the fixture build only (`ci.duckdb`); skipped for any other warehouse. After the fixture `dbt build`:
    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
FIXTURE_DB = REPO / "ci.duckdb"
IS_FIXTURE_BUILD = os.environ.get("FANTASY_WAREHOUSE_DB") == "ci.duckdb" and FIXTURE_DB.exists()


class LineupFlags(unittest.TestCase):
    @unittest.skipUnless(IS_FIXTURE_BUILD, "needs the fixture build (FANTASY_WAREHOUSE_DB=ci.duckdb)")
    def test_results_report_flagged_decisions(self):
        run = subprocess.run([sys.executable, "scripts/readme_results.py", "ci.duckdb"], cwd=REPO,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        # w2 fixture_two has n_missing = 1. The w1 early row has n_platform_missing = 1 but no platform total, so
        # it is not evaluable and must not be counted.
        self.assertIn("of the 4 evaluable decisions, 1 had a player with no score", run.stdout)
        self.assertIn("(no score on the roster 1, no score among the platform's starters 0, illegal slots 0, "
                      "unknown count 0;", run.stdout)
        self.assertIn("Net points without those 1: 3.50 (all evaluable: 0.00).", run.stdout)

    def flags(self, rows: str) -> str:
        sys.path.insert(0, str(REPO / "scripts"))
        from readme_results import lineup_flags
        with duckdb.connect() as con:
            con.execute(f"""
                CREATE TABLE fct_lineup_outcome AS
                SELECT * FROM (VALUES {rows}) AS t (recommended_pts, platform_pts, hindsight_pts, n_missing,
                                                    n_platform_missing, n_illegal)
            """)
            return lineup_flags(con)

    def test_unknown_count_is_flagged(self):
        text = self.flags("(10.0, 8.0, 12.0, 0, 0, 0), (9.0, 8.0, 12.0, NULL, 0, 0)")
        self.assertIn("of the 2 evaluable decisions, 1 had", text)
        self.assertIn("unknown count 1;", text)
        self.assertIn("without those 1: 2.00 (all evaluable: 3.00)", text)

    def test_every_decision_flagged_prints_na(self):
        text = self.flags("(10.0, 8.0, 12.0, 1, 1, 1)")
        self.assertIn("without those 1: n/a (all evaluable: 2.00)", text)


if __name__ == "__main__":
    unittest.main()

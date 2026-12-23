"""The results file says how old its data is, and warns when it is past the health log's freshness limit.

After the fixture `dbt build` (the first test is skipped for any warehouse but `ci.duckdb`):
    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

import duckdb
import yaml  # comes with dbt

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import readme_results  # noqa: E402

FIXTURE_DB = REPO / "ci.duckdb"
IS_FIXTURE_BUILD = os.environ.get("FANTASY_WAREHOUSE_DB") == "ci.duckdb" and FIXTURE_DB.exists()


class DataAge(unittest.TestCase):
    def age_of(self, fetched_at_sql: str) -> str:
        with duckdb.connect() as con:
            con.execute(f"CREATE TABLE fct_fetch_health AS SELECT ({fetched_at_sql})::TIMESTAMPTZ AS fetched_at")
            return readme_results.data_age(con)

    @unittest.skipUnless(IS_FIXTURE_BUILD, "needs the fixture build (FANTASY_WAREHOUSE_DB=ci.duckdb)")
    def test_results_warn_about_old_data(self):
        run = subprocess.run([sys.executable, "scripts/readme_results.py", "ci.duckdb"], cwd=REPO,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        line = next((x for x in run.stdout.splitlines() if x.startswith("Data: ")), "no Data line")
        self.assertIn("latest upstream fetch 2026-09-12 15:00 UTC", line)
        self.assertIn("WARNING: older than the 72 h freshness limit", line)

    def test_fresh_data_has_no_warning(self):
        self.assertNotIn("WARNING", self.age_of("now() - INTERVAL 71 HOUR"))

    def test_just_past_the_limit_warns(self):
        self.assertIn("WARNING: older than", self.age_of("now() - INTERVAL 73 HOUR"))

    def test_no_fetches_warns(self):
        self.assertIn("no upstream fetch is logged", self.age_of("NULL"))

    def test_limit_matches_the_source_freshness_setting(self):
        config = yaml.safe_load((REPO / "models/staging/_sources.yml").read_text(encoding="utf-8"))
        table = next(t for s in config["sources"] for t in s["tables"] if t["name"] == "health_log")
        freshness = table.get("freshness") or table["config"]["freshness"]
        self.assertEqual(freshness["error_after"], {"count": readme_results.FRESHNESS_LIMIT_HOURS, "period": "hour"})


if __name__ == "__main__":
    unittest.main()

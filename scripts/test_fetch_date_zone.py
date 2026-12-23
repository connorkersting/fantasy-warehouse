"""fetch_date is the US Eastern date of the fetch, whatever time zone the DuckDB session runs in.

Runs on the fixture build only (`ci.duckdb`); skipped for any other warehouse. After the fixture `dbt build`:
    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import os
import unittest
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
FIXTURE_DB = REPO / "ci.duckdb"
COMPILED = REPO / "target/compiled/fantasy_warehouse/models/marts/fct_fetch_health.sql"
IS_FIXTURE_BUILD = (os.environ.get("FANTASY_WAREHOUSE_DB") == "ci.duckdb" and FIXTURE_DB.exists()
                    and COMPILED.exists())


@unittest.skipUnless(IS_FIXTURE_BUILD, "needs the fixture build (FANTASY_WAREHOUSE_DB=ci.duckdb)")
class FetchDateZone(unittest.TestCase):
    def test_same_dates_in_every_session_zone(self):
        previous = Path.cwd()
        os.chdir(REPO)  # the staging view reads the fixture CSVs by relative path
        self.addCleanup(os.chdir, previous)
        model = COMPILED.read_text(encoding="utf-8")
        with duckdb.connect(str(FIXTURE_DB), read_only=True) as con:
            for zone in ("UTC", "Asia/Tokyo", "America/New_York"):
                con.execute(f"SET TimeZone='{zone}'")
                dates = con.sql(f"SELECT DISTINCT run_id, fetch_date::VARCHAR FROM ({model}) ORDER BY ALL").fetchall()
                with self.subTest(zone=zone):
                    self.assertEqual([d for _, d in dates], ["2026-09-10", "2026-09-12"])


if __name__ == "__main__":
    unittest.main()

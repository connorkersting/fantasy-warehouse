"""profile_sources.py marks the roster line when a player appears twice in one snapshot. Fixtures only.

    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "fixtures/fantasy-football"
ROSTER = "state/snapshots/2026/w1/startsit/fixture_one/roster.csv"
MARKER = "<-- NOT UNIQUE"


def roster_line(root: Path) -> str:
    run = subprocess.run([sys.executable, "scripts/profile_sources.py", str(root)], cwd=REPO,
                         capture_output=True, text=True, encoding="utf-8", check=True)
    return next(line for line in run.stdout.splitlines() if line.startswith("roster"))


class RosterProfile(unittest.TestCase):
    def test_unique_roster_has_no_marker(self):
        self.assertNotIn(MARKER, roster_line(FIXTURES))

    def test_repeated_player_is_marked(self):
        with tempfile.TemporaryDirectory(prefix="fwh") as tmp:
            root = Path(tmp) / "ff"
            shutil.copytree(FIXTURES, root)
            roster = root / ROSTER
            lines = roster.read_text(encoding="utf-8").splitlines()
            roster.write_text("\n".join([*lines, lines[-1]]) + "\n", encoding="utf-8")
            self.assertIn(MARKER, roster_line(root))


if __name__ == "__main__":
    unittest.main()

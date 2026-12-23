""".env.example sets nothing to an empty string, and the defaults it shows are the ones dbt uses.

    uv run python -m unittest discover -s scripts -p "test_*.py"
"""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = (REPO / ".env.example").read_text(encoding="utf-8")


class EnvExample(unittest.TestCase):
    def test_no_empty_assignment(self):
        # An empty FANTASY_FOOTBALL_DIR makes dbt look for "/state/replay/..." and fail.
        empty = re.findall(r"^\s*(?:export\s+)?(\w+)=\s*$", EXAMPLE, flags=re.MULTILINE)
        self.assertEqual(empty, [])

    def test_defaults_shown_are_the_ones_dbt_uses(self):
        dbt = "".join((REPO / f).read_text(encoding="utf-8") for f in ("profiles.yml", "models/staging/_sources.yml"))
        used = set(re.findall(r"""env_var\(["'](\w+)["'],\s*["']([^"']*)["']\)""", dbt))
        shown = set(re.findall(r"^#\s*(FANTASY_\w+)=(\S+)$", EXAMPLE, flags=re.MULTILINE))
        self.assertEqual(shown, used)


if __name__ == "__main__":
    unittest.main()

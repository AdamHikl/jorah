"""The sandbox placeholder list is kept in three places; they must stay the same list."""

import re
import unittest
from pathlib import Path

from jorah_projects.gitsafe import PLACEHOLDERS

ROOT = Path(__file__).resolve().parents[3]


class PlaceholderListsMatch(unittest.TestCase):
    def test_github_plugin_has_the_same_list(self):
        src = (ROOT / "plugins/jorah-github/github.js").read_text(encoding="utf-8")
        block = re.search(r"export const PLACEHOLDERS = \[(.*?)\];", src, re.S)
        self.assertIsNotNone(block)
        self.assertEqual(re.findall(r'"([^"]+)"', block.group(1)), PLACEHOLDERS)

    def test_prepare_work_repo_has_the_same_list(self):
        src = (ROOT / "scripts/pc/prepare-work-repo.sh").read_text(encoding="utf-8")
        block = re.search(r"^placeholders=\((.*?)\)$", src, re.S | re.M)
        self.assertIsNotNone(block)
        self.assertEqual(block.group(1).split(), PLACEHOLDERS)


if __name__ == "__main__":
    unittest.main()

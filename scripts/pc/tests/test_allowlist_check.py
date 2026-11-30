"""The agentmemory-off patch must keep every live tool except agentmemory__* (review 2026-11-30)."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("allowlist_check", ROOT / "scripts/pc/allowlist-check.py")
ac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ac)

PATCH = ROOT / "config/pc/agentmemory-off.patch.json5"
YOUTUBE = ["youtube_channel", "youtube_videos", "youtube_video_stats", "youtube_retention",
           "youtube_report", "youtube_growth_notes", "youtube_pack"]


class AllowlistCheck(unittest.TestCase):
    def setUp(self):
        self.plist = ac.patch_list(PATCH.read_text(encoding="utf-8"))

    def test_patch_has_no_agentmemory_and_keeps_youtube(self):
        self.assertNotIn("agentmemory__*", self.plist)
        for tool in YOUTUBE:
            self.assertIn(tool, self.plist)
        self.assertEqual(len(self.plist), len(set(self.plist)))
        self.assertEqual(len(self.plist), 48)

    def test_live_list_of_2026_11_30_passes(self):
        live = self.plist[:15] + ["agentmemory__*"] + self.plist[15:]
        self.assertEqual(ac.compare(live, self.plist, drop=["agentmemory__*"]), ([], []))

    def test_stale_patch_is_refused(self):
        stale = [t for t in self.plist if not t.startswith("youtube_")]
        missing, extra = ac.compare(self.plist + ["agentmemory__*"], stale, drop=["agentmemory__*"])
        self.assertEqual(missing, sorted(YOUTUBE))
        self.assertEqual(extra, [])

    def test_new_live_tool_is_refused(self):
        live = self.plist + ["agentmemory__*", "new_tool"]
        self.assertEqual(ac.compare(live, self.plist, drop=["agentmemory__*"]), (["new_tool"], []))


if __name__ == "__main__":
    unittest.main()

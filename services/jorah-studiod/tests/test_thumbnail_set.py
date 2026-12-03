"""The director's thumbnail-set render (contract 4.4, WP-B) as studiod's store reads it: the
worker's state carries the render.json fixture's subset, and the store shows it as present."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent.parent))

from jorah_studiod import store  # noqa: E402


def shared_fixtures():
    """tests/fixtures/director/ of the repo this file is in, found by walking up to the justfile."""
    for d in HERE.parents:
        if (d / "justfile").is_file():
            return d / "tests" / "fixtures" / "director"
    return None


FIX = shared_fixtures()


@unittest.skipIf(FIX is None, "shared fixtures are not deployed")
class ThumbnailSet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def state_with(self, render_file):
        render = json.loads((FIX / render_file).read_text())
        state = json.loads((FIX / "state.json").read_text())
        rec = state["takes"]["t-demo"]
        # the worker's state holds publish()'s subset of render.json
        rec["render"] = {k: render[k] for k in ("folder", "video", "captions", "sha256", "duration_s",
                                                "thumbnails", "overlays")}
        state["worker"] = {"pid": os.getpid(), "heartbeat_at": "2026-12-03T10:00:00Z"}
        (self.root / "state").mkdir()
        (self.root / "state" / "worker.json").write_text(json.dumps(state))
        return store.Store(self.root).worker()

    def test_the_set_render_reads_as_present(self):
        for name in ("render-thumbnail-set.json", "render.json"):
            with self.subTest(render=name):
                if (self.root / "state").exists():
                    (self.root / "state" / "worker.json").unlink()
                    (self.root / "state").rmdir()
                takes, info, problem = self.state_with(name)
                self.assertIsNone(problem)
                t = takes["t-demo"]
                self.assertEqual((t["stage"], t["state"], t["review_ready"]), ("review", "ready", True))
                self.assertEqual(t["render"], {"folder": "renders/t-demo", "duration_s": 37.44,
                                               "thumbnails": "present", "thumbnails_reason": None})
                self.assertEqual(t["cut"], {"source": "jorah", "segments": 3, "seconds": 37.44})


if __name__ == "__main__":
    unittest.main()

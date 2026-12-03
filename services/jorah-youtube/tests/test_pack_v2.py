"""The upload pack spec v2 (ADR 0016, build contract 5): titles, description and tags from the
director's pack step, numbers only from plan.md's Proof, chapters and files from the take's render.
v1 stays byte for byte what it was. The shared fixtures in tests/fixtures/director drive both."""
import copy
import hashlib
import json
import shutil
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from jorah_youtube import pack, text_rules  # noqa: E402
from test_cli import JPEG, NOW, SRT  # noqa: E402
import test_pack_music as music_tests  # noqa: E402


def _fixtures():
    for d in Path(__file__).resolve().parents:
        if (d / "justfile").is_file():
            return d / "tests" / "fixtures" / "director"
    return None


FIX = _fixtures()
NO_FIXTURES = "shared fixtures are not deployed"


def tree(folder):
    h = hashlib.sha256()
    for f in sorted(folder.iterdir()):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


# Recorded from the code before v2 existed (2026-12-03): every file of the v1 pack, names and bytes.
V1_TREES = {"plain": "62364ab756d8bee55cd44a3fd118715a910123b630deb0f917a184d345f78d04",
            "al": "d89a6125f7c2c2812a9bedd7dd1a2cfc3831de4b4bfc6780c579b62193b50f11",
            "cc": "3bc02ea7abdc4b7e111756efcab8f2068e3d2942d229a83b01d3bd8943e3c8e5"}
V1_REFUSALS = {
    "chapters": ({"chapters": [{"at": "0:05", "title": "a"}] * 3}, "the first chapter must start at 0:00"),
    "titles": ({"titles": ["a"]}, "titles: exactly 3 options"),
    "desc": ({"description": "<x>"}, "description: text without < or >"),
    "ip": ({"description": "at 10.0.0.1"}, "the titles, description or tags contain an IP address; the pack stops here"),
    "notag": ({"tags": []}, "tags: a list of at least one"),
}


class PackV1Unchanged(unittest.TestCase):
    def world(self, tracks=None):
        t = music_tests.PackMusic("test_no_music_file_gives_todays_pack")
        t.setUp()
        if tracks:
            t.music(tracks)
        return t

    def test_v1_files_byte_for_byte(self):
        for name, tracks, extra in (("plain", None, {}), ("al", [music_tests.AL_TRACK], {"music": 1}),
                                    ("cc", [music_tests.CC_TRACK, music_tests.AL_TRACK], {"music": 2})):
            with self.subTest(name):
                t = self.world(tracks)
                r = t.build()
                self.assertEqual(r, {**music_tests.TODAY_RESULT, **extra,
                                     "files": r["files"]})
                self.assertNotIn("pack_step_sha256", r)
                self.assertNotIn("pack.md", r["files"])
                self.assertEqual(tree(t.outbox / r["pack"]), V1_TREES[name])

    def test_v1_refusals_word_for_word(self):
        t = self.world()
        for name, (over, reason) in V1_REFUSALS.items():
            with self.subTest(name):
                with self.assertRaises(pack.PackRefused) as e:
                    t.build(**over)
                self.assertEqual(e.exception.reason, reason)

    def test_v1_ignores_v2_keys_as_it_always_has(self):
        t = self.world()
        r = t.build(plan="## 2. Proof\n", pack={"x": 1}, pack_step_sha256="0" * 64)
        self.assertEqual(tree(t.outbox / r["pack"]), V1_TREES["plain"])

    def test_a_bad_version_is_refused(self):
        t = self.world()
        # v True and 1.0 still count as 1, as they did before v2 (Python's 1 == True).
        for v in (0, 3, "2", 2.0, None):
            with self.subTest(v=v):
                with self.assertRaises(pack.PackRefused) as e:
                    t.build(v=v)
                self.assertEqual(e.exception.reason, "the pack spec must be {v: 1, ...} or {v: 2, ...}")


@unittest.skipIf(FIX is None, NO_FIXTURES)
class PackV2(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.renders, self.outbox = root / "renders", root / "outbox"
        self.render = self.renders / "t-demo"
        self.render.mkdir(parents=True)
        self.outbox.mkdir()
        (self.render / "master.mp4").write_bytes(b"video bytes" * 1000)
        (self.render / "master.srt").write_text(SRT)
        for i in (1, 2, 3):
            (self.render / f"thumbnail-{i}.jpg").write_bytes(JPEG)
        self.gate("pass")
        (self.render / "render.json").write_bytes((FIX / "render.json").read_bytes())
        self.step_bytes = (FIX / "steps" / "pack.json").read_bytes()
        self.step = json.loads(self.step_bytes)
        self.plan = (FIX / "plan.md").read_text(encoding="utf-8")

    def gate(self, status):
        video_sha = hashlib.sha256((self.render / "master.mp4").read_bytes()).hexdigest()
        (self.render / "gates.json").write_text(json.dumps(
            {"schema": "jorah-media/leak-gate@1", "status": status, "hits": [], "problems": [],
             "render": {"path": "/x/master.mp4", "sha256": video_sha, "duration_s": 1.0}}))

    def spec(self, plan=None, **pack_over):
        step = {k: copy.deepcopy(self.step[k]) for k in ("titles", "description", "tags")}
        step.update(pack_over)
        return {"v": 2, "slug": "demo-video", "render": "t-demo", "pack": step,
                "plan": self.plan if plan is None else plan,
                "pack_step_sha256": hashlib.sha256(self.step_bytes).hexdigest()}

    def build(self, spec=None, **pack_over):
        return pack.build(spec or self.spec(**pack_over), self.renders, self.outbox, now=NOW)

    def refused(self, reason, spec=None, exact=True, **pack_over):
        with self.assertRaises(pack.PackRefused) as e:
            self.build(spec, **pack_over)
        (self.assertEqual if exact else self.assertIn)(reason, e.exception.reason)
        self.assertEqual(list(self.outbox.iterdir()), [])
        return e.exception.reason

    def test_built_from_the_step_and_the_render(self):
        r = self.build()
        step_sha = hashlib.sha256(self.step_bytes).hexdigest()
        self.assertEqual(r["pack_step_sha256"], step_sha)
        self.assertEqual(r["chapters"], 3)
        self.assertIn("pack.md", r["files"])
        folder = self.outbox / r["pack"]
        self.assertEqual(r["pack"], "2026-11-28-demo-video")
        md = (folder / "pack.md").read_text()
        self.assertEqual(md.split("\n")[0], f"pack step {step_sha[:12]}")
        self.assertIn("## Chapters\n0:00 A small PC, always on\n0:12 The 3 rules\n0:24 Every push needs a yes\n", md)
        self.assertIn("1. My assistant runs on a 45 W PC\n", md)
        plan_sha = hashlib.sha256(self.plan.encode("utf-8")).hexdigest()
        self.assertTrue(md.endswith(f"plan.md sha256 {plan_sha}\n"))
        desc = (folder / "description.txt").read_text()
        self.assertTrue(desc.startswith(self.step["description"] + "\n\nChapters\n0:00 A small PC, always on\n"))
        self.assertEqual((folder / "titles.txt").read_text().split("\n")[0], "1. My assistant runs on a 45 W PC")
        self.assertEqual((folder / "tags.txt").read_text(), "home server, assistant, small pc, safety rules\n")
        manifest = json.loads((folder / "pack.json").read_text())
        self.assertEqual(manifest["plan_sha256"], plan_sha)
        self.assertEqual(manifest["pack_step_sha256"], step_sha)
        self.assertIn("pack.md", [f["name"] for f in manifest["files"]])
        self.assertTrue((folder / "demo-video.mp4").is_file())
        self.assertEqual(sorted(p.name for p in folder.iterdir() if p.name.startswith("thumbnail")),
                         ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg"])

    # --- numbers against plan.md's Proof -----------------------------------------------------------
    def test_numbers_in_the_proof_pass(self):
        titles = ["We cut it to 3.", "45 W all day", "Since 2026-11-20"]
        self.assertEqual(self.build(titles=titles)["status"], "ok")

    def test_proof_3_allows_we_cut_it_to_3(self):
        plan = "# P\n\n## 2. Proof\n3\n\n## 3. Audience\nthe 45 W crowd\n"
        self.assertEqual(self.build(self.spec(plan=plan, titles=["We cut it to 3.", "b", "c"], description="d")).get("status"), "ok")

    def test_a_number_outside_the_proof_is_refused(self):
        self.refused("titles[1] uses the number 4, which isn't in plan.md's Proof",
                     titles=["We cut it to 3.", "We cut it to 4.", "c"])
        # 45 is only outside the Proof here (in ## 3. Audience), so it counts as missing.
        plan = "# P\n\n## 2. Proof\n3\n\n## 3. Audience\nthe 45 W crowd\n"
        self.refused("description uses the number 45, which isn't in plan.md's Proof",
                     self.spec(plan=plan, titles=["a", "b", "c"], description="It runs at 45 W."))
        self.refused("titles[0] uses the number 2027, which isn't in plan.md's Proof",
                     titles=["Plans for 2027", "b", "c"])

    def test_fullwidth_digits_count_as_numbers(self):
        self.refused("titles[0] uses the number 9, which isn't in plan.md's Proof", titles=["Top ９", "b", "c"])

    def test_a_number_over_16_characters_is_refused(self):
        self.refused("titles[0] uses a number longer than 16 characters", titles=["1" * 17, "b", "c"])

    def test_tags_may_hold_any_number(self):
        self.assertEqual(self.build(tags=["top 10"])["status"], "ok")

    def test_no_proof_section_is_refused(self):
        self.refused("plan.md has no ## 2. Proof section", self.spec(plan="# P\n\n## 1. Promise\nx\n"))
        self.refused("plan.md has no ## 2. Proof section", self.spec(plan="### 2. Proof\n3\n"))

    # --- chapters come from render.json -----------------------------------------------------------
    def test_two_chapters_are_refused(self):
        doc = json.loads((FIX / "render.json").read_text())
        doc["chapters"] = doc["chapters"][:2]
        (self.render / "render.json").write_text(json.dumps(doc))
        self.refused("this render has fewer than 3 chapters")

    def test_one_chapter_is_refused(self):
        doc = json.loads((FIX / "render.json").read_text())
        doc["chapters"] = doc["chapters"][:1]
        (self.render / "render.json").write_text(json.dumps(doc))
        self.refused("this render has fewer than 3 chapters")

    def test_a_video_without_chapters_builds_with_no_chapter_list(self):
        # The cut step allows 0 chapters; the worker then writes render.json without a chapters key.
        today = json.loads((FIX / "render-today.json").read_text())
        self.assertNotIn("chapters", today)
        for name, doc in (("no chapters key", today), ("an empty list", {**today, "chapters": []})):
            with self.subTest(name):
                for f in self.outbox.iterdir():
                    shutil.rmtree(f)
                (self.render / "render.json").write_text(json.dumps(doc))
                r = self.build()
                self.assertEqual(r["chapters"], 0)
                folder = self.outbox / r["pack"]
                desc = (folder / "description.txt").read_text()
                self.assertEqual(desc, self.step["description"].strip() + "\n")
                self.assertNotIn("Chapters", desc)
                self.assertNotRegex(desc, r"(?m)^\d+:\d\d ")
                self.assertIn("## Chapters\nnone\n\n## Titles\n", (folder / "pack.md").read_text())
                self.assertEqual(json.loads((folder / "pack.json").read_text())["chapters"], 0)
                self.assertNotIn("chapters included", (folder / "disclosure-checklist.md").read_text())

    def test_a_render_without_render_json_is_still_refused(self):
        (self.render / "render.json").unlink()
        self.refused("render.json can't be read")
        (self.render / "render.json").write_text("[]")
        self.refused("render.json can't be read")

    def test_malformed_chapters_are_refused(self):
        doc = json.loads((FIX / "render.json").read_text())
        for bad in ("x", [{"t": True, "title": "a"}] * 3, [{"t": float("nan"), "title": "a"}] * 3,
                    [{"t": -1, "title": "a"}] * 3, [{"t": 0, "title": 5}] * 3):
            with self.subTest(bad=bad):
                (self.render / "render.json").write_text(json.dumps({**doc, "chapters": bad}))
                self.refused("render.json's chapters are malformed")

    def test_chapter_titles_get_the_step_text_rules(self):
        doc = json.loads((FIX / "render.json").read_text())
        for title, reason in (("a\u202eb", "chapters[1].title holds a character that isn't allowed"),
                              ("a\u200bb", "chapters[1].title holds a character that isn't allowed"),
                              ("see evil.com", "chapters[1].title holds a link"),
                              ("ask @scam", "chapters[1].title holds a handle"),
                              ("x" * 81, "chapters[1].title is too long (max 80)")):
            with self.subTest(title=title):
                chapters = [dict(c) for c in doc["chapters"]]
                chapters[1]["title"] = title
                (self.render / "render.json").write_text(json.dumps({**doc, "chapters": chapters}))
                self.refused(reason)

    def test_chapters_too_close_are_refused_as_before(self):
        doc = json.loads((FIX / "render.json").read_text())
        doc["chapters"] = [{"t": 0, "title": "a"}, {"t": 5.5, "title": "b"}, {"t": 30, "title": "c"}]
        (self.render / "render.json").write_text(json.dumps(doc))
        self.refused("chapters must be at least 10 seconds apart, in order")

    # --- the step's text rules (pack forms) -------------------------------------------------------
    def test_links_and_handles_in_the_step_are_refused(self):
        self.refused("titles[0] holds a link", titles=["see example.blog", "b", "c"])
        self.refused("description holds a link", description="Code at https://github.com/x")
        self.refused("tags[0] holds a handle", tags=["@someone"])
        self.refused("titles[2] holds a character that isn't allowed", titles=["a", "b", "c|d"])
        self.refused("description holds a character that isn't allowed", description="a <b> c")
        self.refused("titles[0] is too long (max 60)", titles=["x" * 101, "b", "c"])

    def test_a_title_is_at_most_60_code_points(self):
        # Lead's ruling B: 60 characters (code points) for the director's titles; v1 keeps 100.
        for title in ("x" * 60, "\U0001F600" * 60, "  " + "y" * 60 + "  "):
            with self.subTest(n=len(title)):
                for f in self.outbox.iterdir():
                    shutil.rmtree(f)
                r = self.build(titles=[title, "b", "c"])
                self.assertEqual((self.outbox / r["pack"] / "titles.txt").read_text().split("\n")[0],
                                 "1. " + title.strip())
        for f in self.outbox.iterdir():
            shutil.rmtree(f)
        for title in ("x" * 61, "\U0001F600" * 61):
            with self.subTest(n=len(title)):
                self.refused("titles[1] is too long (max 60)", titles=["a", title, "c"])

    def test_a_cc_by_credit_passes_the_link_rule(self):
        (self.render / "music.json").write_text(json.dumps(
            {"schema": "jorah-media/render-music@1", "take": "t-demo", "edited": True, "tracks": [music_tests.CC_TRACK],
             "cues": [{"id": "intro", "track": music_tests.CC_SHA, "start_s": 0.0, "end_s": 18.4}]}))
        r = self.build()
        self.assertEqual(r["music"], 1)
        desc = (self.outbox / r["pack"] / "description.txt").read_text()
        self.assertIn("\nMusic\n" + music_tests.CREDIT + "\n", desc)

    # --- the spec itself --------------------------------------------------------------------------
    def test_spec_and_step_shape(self):
        s = self.spec()
        self.refused("the v2 pack spec has a missing or unknown key", {**s, "chapters": []})
        self.refused("the v2 pack spec has a missing or unknown key", {k: v for k, v in s.items() if k != "plan"})
        self.refused("pack_step_sha256 must be 64 hex characters", {**s, "pack_step_sha256": "A" * 64})
        self.refused("plan must be plan.md's text, at most 64 KB", {**s, "plan": 5})
        self.refused("plan must be plan.md's text, at most 64 KB", {**s, "plan": "## 2. Proof\n" + "x" * 65536})
        self.refused("plan must be plan.md's text, at most 64 KB", {**s, "plan": "\ud800"})
        self.refused("the pack step must hold titles, description and tags", {**s, "pack": {"titles": []}})
        self.refused("the pack step has an unknown key", {**s, "pack": {**s["pack"], "chapters": []}})
        self.refused("titles: exactly 3 options", titles=["a", "b"])
        self.refused("tags: 1 to 30 of them", tags=[])
        self.refused("tags: 1 to 30 of them", tags=["a"] * 31)
        self.refused("slug: lowercase letters, digits and -, up to 48", {**s, "slug": "Demo"})
        self.refused("there is no render folder t-other", {**s, "render": "t-other"})

    def test_a_reason_never_echoes_step_text(self):
        marker = "zqxmarker"
        for over in ({"titles": [f"{marker}.com", "b", "c"]}, {"tags": [f"@{marker}"]},
                     {"description": f"{marker} <"}, {"titles": [f"{marker} 77", "b", "c"]}):
            with self.subTest(over=over):
                self.assertNotIn(marker, self.refused("", exact=False, **over))

    def test_an_ip_is_refused_as_a_leak_before_the_number_check_can_echo_it(self):
        for over in ({"titles": ["a", "reachable on 10.0.0.1", "c"]},
                     {"description": "It answers on 192.168.1.10 at home."},
                     {"description": "It answers on \uff11\uff10.0.0.1 at home."}):
            with self.subTest(over=over):
                reason = self.refused("the titles, description or tags contain an IP address; the pack stops here",
                                      **over)
                self.assertNotIn("0.0.1", reason)
                self.assertNotIn("168", reason)

    def test_text_leaks_run_on_the_nfkc_form_too(self):
        key = "\uff53\uff4b\uff0d" + "\uff21" * 20          # fullwidth "sk-AAAA..."
        ip = "\uff11\uff19\uff12\uff0e\uff11\uff16\uff18\uff0e\uff11\uff0e\uff12\uff10"   # fullwidth 192.168.1.20
        self.assertIsNone(pack.text_leak(key))
        self.assertIsNone(pack.text_leak(ip))
        for what, over in (("a key-like string", {"tags": ["\uff53\uff4b-" + "A" * 20]}),
                           ("a key-like string", {"titles": ["a", "token " + key, "c"]}),
                           ("a key-like string", {"description": "The token is " + key + " here."}),
                           ("an IP address", {"titles": ["served from " + ip, "b", "c"]}),
                           ("an IP address", {"description": "It answers on " + ip + " at home."})):
            with self.subTest(over=over):
                reason = self.refused(f"the titles, description or tags contain {what}; the pack stops here", **over)
                self.assertNotIn("168", reason)

    def test_an_empty_description_is_refused_by_the_step_rule(self):
        for desc in ("", "  \n \n "):
            with self.subTest(desc=desc):
                self.refused("description is empty", description=desc)

    # --- every existing check still refuses for v2 ------------------------------------------------
    def test_the_leak_gate_still_stops_it(self):
        self.gate("fail")
        self.refused("the leak gate didn't pass for this render; the pack stops here")
        (self.render / "gates.json").unlink()
        self.refused("the leak gate hasn't run on this render (no gates.json)")

    def test_text_leaks_still_stop_it(self):
        plan = self.plan.replace("## 3. Audience", "- reachable on 10.0.0.1\n\n## 3. Audience")
        self.refused("the titles, description or tags contain an IP address; the pack stops here",
                     self.spec(plan=plan, description="It answers on 10.0.0.1 at home."))

    def test_sizes_still_stop_it(self):
        self.refused("description with chapters is over YouTube's 5000 bytes", description="\U0001F600" * 1999)
        self.refused("tags are over YouTube's 500 characters in all", tags=["a" * 20] * 30)

    def test_captions_and_thumbnails_still_checked(self):
        (self.render / "master.srt").write_text("not srt\n")
        self.refused("captions: cue 1 isn't valid SRT", exact=False)
        (self.render / "master.srt").write_text(SRT)
        (self.render / "thumbnail-2.jpg").write_bytes(b"GIF89a")
        self.refused("thumbnail thumbnail-2.jpg must be a JPEG or PNG")
        (self.render / "thumbnail-2.jpg").unlink()
        self.refused("thumbnail thumbnail-2.jpg isn't in the render folder")

    def test_the_music_record_and_credit_still_checked(self):
        (self.render / "music.json").write_text("not json")
        self.refused("music.json can't be read")
        bad = {**music_tests.CC_TRACK, "credit": "Easy Lemon by someone"}
        (self.render / "music.json").write_text(json.dumps(
            {"schema": "jorah-media/render-music@1", "take": "t-demo", "edited": True, "tracks": [bad], "cues": []}))
        self.refused("music.json: a Creative Commons track has no valid credit")
        (self.render / "music.json").unlink()
        doc = json.loads((FIX / "render.json").read_text())
        (self.render / "render.json").write_text(json.dumps({**doc, "music": {"sha256": "b" * 64}}))
        self.refused("render.json says the video has music but music.json is missing")


@unittest.skipIf(FIX is None, NO_FIXTURES)
class SharedTextRules(unittest.TestCase):
    """tests/fixtures/director/text-rules.json, which the JS copy runs too."""

    def verdict(self, case):
        family, value, field = case["family"], case["input"], case["field"]
        try:
            if family == "script":
                text_rules.script_lines(value)
                return "ok", None, None
            if family == "pack_description":
                out = text_rules.description(value, field, case["max"])
            else:
                form = {"step_text": "step", "code_line": "code", "pack_text": "pack"}[family]
                out = text_rules.text(value, field, case["max"], form)
        except text_rules.TextRefused as e:
            r = e.reason
            kind = ("script_breaks" if "line breaks" in r else "chars" if "character" in r else "link" if "link" in r
                    else "handle" if "handle" in r else "too_long" if "too long" in r
                    else "empty" if r.endswith(" is empty") else "other")
            return kind, r, None
        # As pack.py checks the joined text: TEXT_LEAKS on the raw and the NFKC form.
        if family in ("pack_text", "pack_description") and (
                pack.text_leak(out) or pack.text_leak(unicodedata.normalize("NFKC", out))):
            return "leak", None, out
        return "ok", None, out

    def test_cases(self):
        cases = json.loads((FIX / "text-rules.json").read_text(encoding="utf-8"))["cases"]
        self.assertGreater(len(cases), 0)
        for case in cases:
            with self.subTest(case["name"]):
                verdict, reason, out = self.verdict(case)
                self.assertEqual(verdict, case["verdict"])
                if "reason" in case:
                    self.assertEqual(reason, case["reason"])
                if "normalised" in case:
                    self.assertEqual(out, case["normalised"])

    def test_number_tokens(self):
        for case in json.loads((FIX / "text-rules.json").read_text(encoding="utf-8"))["number_tokens"]:
            with self.subTest(case["name"]):
                self.assertEqual(text_rules.number_tokens(case["input"]), case["tokens"])


if __name__ == "__main__":
    unittest.main()

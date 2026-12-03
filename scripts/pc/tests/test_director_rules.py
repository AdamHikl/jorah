"""The video director's rules (workspace/DIRECTOR.md, ADR 0016) and Main's side in the youtube-video skill.

The director starts with no context but DIRECTOR.md, the strategy copy and a short brief, and its
step files are machine-checked, so the formats, headings, refusals and reply line it is given are
pinned here. Its examples must be the shared fixtures that the plugin's tests already pass.
"""

import json
import re
import sys
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DIRECTOR = ROOT / "workspace/DIRECTOR.md"
SKILL = ROOT / "workspace/skills/youtube-video/SKILL.md"
HEADINGS = ("## 1. Promise", "## 2. Proof", "## 3. Audience", "## 4. Hook", "## 5. Beats", "## 6. Cut",
            "## 7. Overlays", "## 8. Package", "## 9. Log")
REPLY = "steps changed: <step names>; questions for Adam: see plan.md ## 9"
# Build contract section 3, word for word: the refusals a step file can earn.
REFUSALS = (
    "there is no step file for this step", "the step file can't be read", "the step file is not valid JSON",
    "the step file has an unknown key", "the step file names another slug or take",
    "<field> is not a phrase id", "<field> must be a whole number",
    "apply the cut step first", "the cut step has no selection yet", "this take belongs to another slug",
    "overlays are text only (no still, insert or src)", "<field> holds a link", "<field> holds a handle",
    "<field> is too long (max N)", "<field> holds a character that isn't allowed",
    "thumbnail text is more than 4 words", "specs[i].<field> can't start with -",
    "segments[i] is not consecutive phrases of one clip", "chapters[i] must start a segment",
    "chapters[i].title uses a number that isn't in plan.md's Proof", "the shelf has no tracks for that mood",
    "chapter <n> is above the take's <k> chapters", "phrase <p> is not in the cut",
    "line <n> is outside the script's <k> lines", "music anchors are phrases or chapters, not lines",
    "the script can't be read", "the script has line breaks other than \\n", "plan.md has no ## 2. Proof section",
    "write the pack step first", "<field> uses the number <tok>, which isn't in plan.md's Proof",
    "this render has fewer than 3 chapters", "render.json can't be read",
)
STEPS = ("cut", "overlays", "thumbnail", "music", "pack")


def repo_root():
    """The checkout holding the shared fixtures, or None on a deployed copy (no justfile)."""
    for folder in Path(__file__).resolve().parents:
        if (folder / "justfile").is_file():
            return folder
    return None


def json_examples(text):
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", text, re.S)]


class DirectorRules(unittest.TestCase):
    def setUp(self):
        self.text = DIRECTOR.read_text(encoding="utf-8")

    def test_under_20000_characters(self):
        self.assertLess(len(self.text), 20000)

    def test_strategy_copy_equals_the_strategy(self):
        self.assertEqual((ROOT / "workspace/youtube/strategy.md").read_bytes(),
                         (ROOT / "docs/youtube-strategy.md").read_bytes())

    def test_the_nine_plan_headings_word_for_word_in_order(self):
        self.assertIn("```\n" + "\n".join(HEADINGS) + "\n```", self.text)

    def test_the_reply_line(self):
        self.assertIn("```\n" + REPLY + "\n```", self.text)

    def test_every_refusal_is_explained(self):
        missing = [r for r in REFUSALS if f'"{r}"' not in self.text]
        self.assertEqual(missing, [])

    def test_no_invisible_characters(self):
        bad = [hex(ord(c)) for c in self.text
               if c != "\n" and unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn")]
        self.assertEqual(bad, [])

    def test_the_pack_caps_and_its_youtube_refusals(self):
        self.assertIn("exactly 3, each at most 60 characters", self.text)
        self.assertIn("at most 500 characters in all, counted with a comma between tags", self.text)
        for r in ("tags are over YouTube's 500 characters in all",
                  "description with chapters is over YouTube's 5000 bytes",
                  "description with chapters and the music credit is over YouTube's 5000 bytes"):
            self.assertIn(f'"{r}"', self.text)
        pack = repo_root()
        if pack is not None:
            source = (pack / "services/jorah-youtube/jorah_youtube/pack.py").read_text(encoding="utf-8")
            for r in ("tags are over YouTube's 500 characters in all",
                      "description with chapters is over YouTube's 5000 bytes",
                      "description with chapters and the music credit is over YouTube's 5000 bytes"):
                self.assertIn(r, source)

    def test_pack_titles_are_60_with_the_reason(self):
        # ADR 0016 section 9: three whole titles must fit on Adam's 512-code-point approval card.
        self.assertIn("exactly 3, each at most 60 characters", self.text)
        self.assertIn("Why 60: Adam approves the pack on a 500-character card", self.text)
        self.assertIn("cut off in search results", self.text)

    def test_a_take_with_no_plan_can_be_adopted(self):
        self.assertIn("A take with no plan yet is yours to adopt", self.text)

    def test_not_a_bootstrap_file(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_bootstrap_budget
        self.assertNotIn("DIRECTOR.md", test_bootstrap_budget.FILES)

    def test_one_example_per_step_and_each_is_a_shared_fixture(self):
        root = repo_root()
        if root is None:
            self.skipTest("shared fixtures are not deployed")
        fixtures = root / "tests/fixtures/director/steps"
        examples = json_examples(self.text)
        by_schema = {}
        for example in examples:
            by_schema.setdefault(example["schema"], []).append(example)
        self.assertEqual(sorted(by_schema), sorted(f"jorah-video/step-{s}@1" for s in STEPS))
        for step in STEPS:
            fixture = json.loads((fixtures / f"{step}.json").read_text(encoding="utf-8"))
            found = by_schema[f"jorah-video/step-{step}@1"]
            if step == "cut":
                before = {k: fixture[k] for k in ("schema", "slug", "rules")} | {"take": None}
                self.assertEqual(found, [before, fixture])
            else:
                self.assertEqual(found, [fixture], step)


class SkillMainSide(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding="utf-8")

    def test_the_spawn_call(self):
        self.assertIn('sessions_spawn({ agentId: "deep", model: "anthropic/claude-fable-5-2", thinking: "high", '
                      'task: "You are deep. For this job follow DIRECTOR.md.', self.text)

    def test_the_two_fixed_sentences(self):
        self.assertIn('"the director is running on <resolvedModel>, not Fable"', self.text)
        self.assertIn('"This chat is now marked because the director read outside text; /new clears it."', self.text)

    def test_steps_in_order_and_the_pack_after_the_run(self):
        calls = re.findall(r'video_apply\(\{ slug: "<slug>", take: "<take>", step: "(\w+)" \}\)', self.text)
        self.assertEqual(calls, ["cut", "overlays", "thumbnail", "music"])
        self.assertIn('youtube_pack({ slug: "<slug>", take: "<take>" })', self.text)
        self.assertIn("no director run is going on", self.text)
        self.assertIn("API key", self.text)

    def test_calls_use_placeholders_and_say_where_they_come_from(self):
        # A literal example slug would be copied into a real call by a small model.
        self.assertNotIn("demo-video", self.text)
        self.assertNotIn("t-demo", self.text)
        self.assertIn("`<slug>` is the video's folder in `youtube/`", self.text)
        self.assertIn("`<take>` is the take's name as `video_status` lists it", self.text)
        self.assertIn("Slug: <slug>. Take: <take>.", self.text)

    def test_a_new_cut_reapplies_the_steps_that_hang_on_it(self):
        self.assertIn("When the cut is applied again, apply overlays, thumbnail and music after it too", self.text)
        director = DIRECTOR.read_text(encoding="utf-8")
        self.assertIn("Whenever the cut changes, rewrite overlays.json and music.json and list them", director)

    def test_a_pack_refusal_goes_back_to_the_director_except_the_leak_gate(self):
        self.assertIn("If it refuses because of the leak gate, tell Adam and stop.", self.text)
        self.assertIn('on his yes, spawn the director once more with "youtube_pack refused: <the reason, word for word>."',
                      self.text)

    def test_pack_text_matches_the_v2_pack_and_the_card(self):
        self.assertNotIn("4,500", self.text)
        self.assertNotIn("links the sources", self.text)
        self.assertNotIn("up to 100 characters", self.text)
        self.assertIn("3 titles of at most 60 characters", self.text)
        self.assertIn("the tag count and the start of the description", self.text)
        self.assertIn("read description.txt", self.text)

    def test_a_take_with_no_plan_goes_to_the_director(self):
        # ADR 0016 section 9: youtube_pack has no path for a take without a director plan, and Main
        # never writes pack text itself.
        self.assertIn('Say exactly "This take has no director plan, so I\'m asking Fable to plan it and write its '
                      'pack step."', self.text)
        self.assertIn("It has no path for a take without a director plan", self.text)
        self.assertIn("You never write titles, a description, tags or chapters yourself, in a file or in chat",
                      self.text)
        self.assertNotRegex(self.text, r"give (them|titles?|a description|tags) in chat")
        self.assertNotIn("You write no pack text into a file.", self.text)

    def test_no_tool_line_is_gone(self):
        self.assertNotIn("You have no tool to edit video", self.text)
        self.assertNotIn("Adam makes the thumbnails, uploads", self.text)


if __name__ == "__main__":
    unittest.main()

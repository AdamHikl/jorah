import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jorah_voice.rooms import Rooms, load_rooms, parse_rooms

REPO_ROOMS = Path(__file__).resolve().parents[3] / "config" / "rooms.json"


def arm_rooms():
    rooms, errors = parse_rooms({"version": 1, "rooms": {"arm": {"aliases": ["arm", "arm room"]}}})
    assert errors == [], errors
    return rooms


class Registry(unittest.TestCase):
    def test_the_repos_registry_has_the_arm_room(self):
        rooms, errors = load_rooms(str(REPO_ROOMS))
        self.assertEqual(errors, [])
        self.assertEqual(rooms.ids, ["arm"])
        self.assertEqual(rooms.for_key("agent:arm:main").id, "arm")
        self.assertIsNone(rooms.for_key("agent:main:main"))
        self.assertIsNone(rooms.for_key("agent:arm:other"))

    def test_missing_unreadable_or_invalid_file_means_no_rooms(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing, errors = load_rooms(str(Path(tmp) / "nope.json"))
            self.assertFalse(missing)
            self.assertEqual(len(errors), 1)
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json")
            rooms, errors = load_rooms(str(bad))
            self.assertFalse(rooms)
            self.assertEqual(errors, ["the rooms file isn't valid JSON"])
            wrong = Path(tmp) / "wrong.json"
            wrong.write_text(json.dumps({"version": 2, "rooms": {"arm": {}}}))
            rooms, errors = load_rooms(str(wrong))
            self.assertFalse(rooms)
            self.assertEqual(len(errors), 1)
        self.assertEqual(load_rooms("")[1], [])
        self.assertFalse(load_rooms("")[0])

    def test_a_bad_room_is_left_out_and_the_rest_kept(self):
        rooms, errors = parse_rooms({"version": 1, "rooms": {
            "arm": {"aliases": ["arm room"]},
            "main": {"aliases": ["boss"]},          # reserved agent
            "Deep": {},                              # not lower-case
            "web": {"aliases": ["Web Site!"]},       # bad alias
            "x" * 41: {},                            # too long
            "notes": "not an object",
        }})
        self.assertEqual(rooms.ids, ["arm"])
        self.assertEqual(len(errors), 5)
        self.assertIsNone(rooms.for_key("agent:main:main"))
        self.assertEqual(rooms.route("boss, status"), (None, "boss, status"))

    def test_a_name_two_rooms_share_routes_to_neither(self):
        rooms, errors = parse_rooms({"version": 1, "rooms": {
            "arm": {"aliases": ["robot"]}, "leg": {"aliases": ["robot"]}}})
        self.assertEqual(rooms.ids, ["arm", "leg"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(rooms.route("Robot, status"), (None, "Robot, status"))
        self.assertEqual(rooms.route("Leg, status")[0].id, "leg")

    def test_no_rooms_routes_nothing(self):
        self.assertEqual(Rooms().route("Arm, status"), (None, "Arm, status"))
        self.assertFalse(Rooms())


class Routing(unittest.TestCase):
    def setUp(self):
        self.rooms = arm_rooms()

    def routed(self, text):
        room, rest = self.rooms.route(text)
        return (room.id if room else None), rest

    def test_the_settled_forms_go_to_the_room_without_the_name(self):
        for text, rest in [
            ("Arm, what's the status?", "what's the status?"),
            ("Arm: status", "status"),
            ("Arm. Status, please.", "Status, please."),
            ("arm run the tests", "run the tests"),
            ("arm room, status", "status"),
            ("Arm room. Status", "Status"),
            ("ARM, STATUS", "STATUS"),
            ("  \"Arm, status", "status"),
            ("Arm - status", "status"),
            ("Arm… status", "status"),
        ]:
            self.assertEqual(self.routed(text), ("arm", rest), text)

    def test_a_word_that_only_begins_with_the_name_stays_with_main(self):
        for text in ["armchair is comfy", "Armchair, please", "arm's build is green", "armed and ready",
                     "arm-based boards", "Hello arm, status", "The arm, status"]:
            self.assertEqual(self.routed(text), (None, text), text)

    def test_a_name_with_nothing_after_it_stays_with_main(self):
        for text in ["Arm.", "Arm", "arm room", "Arm room?", "Arm, ...", ""]:
            self.assertEqual(self.routed(text), (None, text), text)

    def test_the_longest_name_wins(self):
        # "arm room, status" must not leave "room, status" for the room.
        self.assertEqual(self.routed("arm room status"), ("arm", "status"))
        self.assertEqual(self.routed("arm-room, status"), ("arm", "status"))

    def test_the_room_key_is_its_own_main_session(self):
        room, _ = self.rooms.route("Arm, status")
        self.assertEqual(room.key, "agent:arm:main")


if __name__ == "__main__":
    unittest.main()

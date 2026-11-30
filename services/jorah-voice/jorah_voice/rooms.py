"""Project rooms for voice (issue #37): "Arm, what's the status?" goes to the arm room.

A room is an OpenClaw agent whose own main session, agent:<room>:main, is where Adam talks about one
project. The registry is config/rooms.json, deployed to /opt/jorah/config/rooms.json; jorah-guard reads
the same file and decides what a room may do. Voice only routes: it never widens what a turn may do,
because a spoken turn keeps voice rules in any room.

A turn that starts with a room's name or alias goes to that room, for that turn only, with the name
taken off the front. The accepted forms were settled from transcripts (#36 open question 6): "Arm, …",
"Arm: …", "Arm. …", "arm …" and "arm room, …". A word that only begins with a name ("armchair", "arm's")
is not a room. A name with nothing after it stays with the session's own chat.
"""

import json
import re
from typing import NamedTuple

DEFAULT_ROOMS_FILE = "/opt/jorah/config/rooms.json"

# Kept the same as plugins/jorah-guard/lib/rooms.js. The guard checks the rest of each entry.
_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
_RESERVED = frozenset({"main", "deep", "background", "reader", "claude", "codex", "gemini", "jorah"})
_ALIAS = re.compile(r"[a-z][a-z0-9 -]{0,39}")
# What may follow a name: the end, or a space or punctuation, never another letter, digit or apostrophe.
_AFTER_NAME = r"(?=$|[\s,.:;!?…–—])"
_SEPARATOR = re.compile(r"[\s,.:;!?…–—-]+")
# Speech recognition sometimes puts quotes or an ellipsis before the first word.
_LEADING = re.compile(r"^[\s\"'“”‘’….,-]*")


class Room(NamedTuple):
    id: str
    key: str


def _name_pattern(alias):
    words = alias.replace("-", " ").split()
    return re.compile(r"[\s-]+".join(re.escape(w) for w in words) + _AFTER_NAME, re.IGNORECASE)


class Rooms:
    """The checked registry. Rooms() is no rooms: every turn stays with the session's own chat."""

    def __init__(self, rooms=(), names=()):
        self._by_key = {room.key: room for room in rooms}
        # (alias, pattern, room), longest alias first, so "arm room" wins over "arm".
        self._names = sorted(((alias, _name_pattern(alias), room) for alias, room in names),
                             key=lambda entry: -len(entry[0]))

    def __bool__(self):
        return bool(self._by_key)

    @property
    def ids(self):
        return sorted(room.id for room in self._by_key.values())

    def for_key(self, key):
        """The room whose main session `key` is, or None."""
        return self._by_key.get(key) if isinstance(key, str) else None

    def route(self, text):
        """(room, rest) when `text` starts with a room's name and has words after it, else (None, text)."""
        if not self._names or not isinstance(text, str):
            return None, text
        start = _LEADING.match(text).end()
        for _alias, pattern, room in self._names:
            found = pattern.match(text, start)
            if not found:
                continue
            gap = _SEPARATOR.match(text, found.end())
            rest = text[gap.end():].strip() if gap else ""
            if not any(ch.isalnum() for ch in rest):
                return None, text
            return room, rest
        return None, text


def parse_rooms(data):
    """(Rooms, errors) from the registry's JSON value. A bad entry is left out and named in errors."""
    errors = []
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("rooms"), dict):
        return Rooms(), ["rooms file: needs version 1 and a rooms object"]
    rooms = []
    names = {}
    for room_id, entry in data["rooms"].items():
        label = str(room_id)[:40]
        if not isinstance(room_id, str) or not _ID.fullmatch(room_id) or room_id in _RESERVED:
            errors.append(f"room {label}: the id must be lower-case letters, digits and dashes, and not a reserved agent")
            continue
        if not isinstance(entry, dict):
            errors.append(f"room {label}: not an object")
            continue
        raw = entry.get("aliases", [])
        aliases = [str(a).strip().lower() for a in raw] if isinstance(raw, list) else None
        if aliases is None or any(not _ALIAS.fullmatch(a) for a in aliases):
            errors.append(f"room {label}: aliases must be short lower-case words")
            continue
        room = Room(room_id, f"agent:{room_id}:main")
        rooms.append(room)
        for alias in dict.fromkeys([room_id, *aliases]):
            names.setdefault(" ".join(alias.replace("-", " ").split()), []).append(room)
    pairs = []
    for alias, owners in names.items():
        if len({room.id for room in owners}) > 1:
            # Two rooms answering to one name: neither gets it, so a turn never goes to the wrong one.
            errors.append(f"name {alias[:40]}: more than one room has it, so it routes to none")
            continue
        pairs.append((alias, owners[0]))
    return Rooms(rooms, pairs), errors


def load_rooms(path=DEFAULT_ROOMS_FILE):
    """(Rooms, errors). A missing, unreadable or invalid file means no rooms; it never raises."""
    if not path:
        return Rooms(), []
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return Rooms(), [f"no rooms file at {path}"]
    except OSError as error:
        return Rooms(), [f"can't read the rooms file: {error.strerror}"]
    except ValueError:
        return Rooms(), ["the rooms file isn't valid JSON"]
    return parse_rooms(data)

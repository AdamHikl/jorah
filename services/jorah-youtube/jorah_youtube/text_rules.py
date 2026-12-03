"""The director's text rules (ADR 0016, build contract 2.0), the Python copy.

plugins/jorah-video/lib/text-rules.js is the JS copy; both run tests/fixtures/director/text-rules.json,
so a change here needs the same change there. pack.py uses the pack forms (wide LINK and HANDLE) on
the pack step's own titles, description and tags.

JS's \\p{L}, \\p{N} and \\p{M} have no Python `re` form, so the wide patterns run on a copy of the text
where each character is replaced by one stand-in (an ASCII character stays itself, any other letter
becomes \\x01, any other number \\x02, any mark \\x04, anything else \\x03). The copy has the same length.

The wide LINK rule has no \\b: an ASCII \\b sees no edge around a label of non-ASCII letters (пример.рф)
and none at an underscore (my_site.com), so both slipped through. Its edges are lookarounds over the
label characters instead (a letter, a number, a mark, _ or -), on the NFKC form. Prose keeps its old
verdicts: "v2.0", "e.g. this" and "3.5 hours" pass, and "konec.Další" is refused as it always was.
"""
import re
import unicodedata

CHARS_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn"}
FORBIDDEN = set("<>`|")
OTHER_BREAKS = re.compile("[\v\f\x1c-\x1e\x85  ]")
TLDS = r"com|net|org|io|dev|app|ai|co|cz|sk|me|tv|gg|ly|sh|so|xyz|ts\.net"
LINK = re.compile(r"https?://|www\.|\b[a-z0-9-]+\.(?:" + TLDS + r")\b", re.I | re.ASCII)
LINK_CODE = re.compile(r"https?://|www\.", re.I | re.ASCII)
HANDLE = re.compile(r"(?:^|[^A-Za-z0-9_])@[A-Za-z0-9_.]{2,}")
# On the stand-in copy: [A-Za-z\x01] is \p{L}, [0-9\x02] is \p{N}, \x04 is \p{M}. The JS form is
# https?://|www\.|(?<![\p{L}\p{N}\p{M}_-])[\p{L}\p{N}\p{M}_-]+\.(?:\p{L}\p{M}*){2,}(?![\p{L}\p{N}\p{M}_])  (iu)
LINK_WIDE = re.compile(r"https?://|www\.|(?<![A-Za-z0-9\x01\x02\x04_-])[A-Za-z0-9\x01\x02\x04_-]+"
                       r"\.(?:[A-Za-z\x01]\x04*){2,}(?![A-Za-z0-9\x01\x02\x04_])", re.I | re.ASCII)
HANDLE_WIDE = re.compile(r"@[A-Za-z0-9\x01\x02_.-]{2,}", re.ASCII)
NUMBER = re.compile(r"\d[\d,.]*%?")  # Unicode \d, as \p{Nd} in the JS copy
NUMBER_MAX = 16


class TextRefused(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def bad_char(ch, newline_ok=False):
    if ch == "\n" and newline_ok:
        return False
    o = ord(ch)
    return (unicodedata.category(ch) in CHARS_CATEGORIES or 0xFE00 <= o <= 0xFE0F or 0xE0100 <= o <= 0xE01EF)


def chars_ok(value, newline_ok=False):
    return not any(bad_char(ch, newline_ok) for ch in value)


def _stand_in(text):
    out = []
    for ch in text:
        if ord(ch) < 128:
            out.append(ch)
        elif unicodedata.category(ch).startswith("L"):
            out.append("\x01")
        elif unicodedata.category(ch).startswith("N"):
            out.append("\x02")
        elif unicodedata.category(ch).startswith("M"):
            out.append("\x04")
        else:
            out.append("\x03")
    return "".join(out)


def has_link(text, form="step"):
    n = unicodedata.normalize("NFKC", text)
    if form == "pack":
        return bool(LINK_WIDE.search(_stand_in(n)))
    return bool((LINK_CODE if form == "code" else LINK).search(n))


def has_handle(text, form="step"):
    n = unicodedata.normalize("NFKC", text)
    if form == "pack":
        return bool(HANDLE_WIDE.search(_stand_in(n)))
    return bool(HANDLE.search(n))


def _link_and_handle(text, field, form):
    if has_link(text, form):
        raise TextRefused(f"{field} holds a link")
    if has_handle(text, form):
        raise TextRefused(f"{field} holds a handle")


def text(value, field, cap, form="step"):
    """A TEXT field → its stored form (whitespace collapsed, ends trimmed), or TextRefused.
    form: "step" (narrow LINK), "code" (a code_callout line: only https?:// and www.) or "pack" (wide)."""
    if not isinstance(value, str):
        raise TextRefused(f"{field} must be text")
    if not chars_ok(value):
        raise TextRefused(f"{field} holds a character that isn't allowed")
    t = re.sub(r"\s+", " ", value).strip()
    if any(ch in FORBIDDEN for ch in t):
        raise TextRefused(f"{field} holds a character that isn't allowed")
    if not t:
        raise TextRefused(f"{field} is empty")
    if len(t) > cap:
        raise TextRefused(f"{field} is too long (max {cap})")
    _link_and_handle(t, field, form)
    return t


def description(value, field="description", cap=2000):
    """The pack step's description: CHARS with \\n allowed, no < or >, the wide LINK and HANDLE rules.
    Stored as given (pack.py tidies blank lines as it always has)."""
    if not isinstance(value, str):
        raise TextRefused(f"{field} must be text")
    if not chars_ok(value, newline_ok=True) or "<" in value or ">" in value:
        raise TextRefused(f"{field} holds a character that isn't allowed")
    if not value.strip():
        raise TextRefused(f"{field} is empty")
    if len(value) > cap:
        raise TextRefused(f"{field} is too long (max {cap})")
    _link_and_handle(value, field, "pack")
    return value


def script_lines(raw):
    """A script's lines, split on \\n only with a trailing \\r stripped; other breaks are refused."""
    if OTHER_BREAKS.search(raw):
        raise TextRefused("the script has line breaks other than \\n")
    return [line[:-1] if line.endswith("\r") else line for line in raw.split("\n")]


def number_tokens(value):
    """The number tokens of the text's NFKC form, each with trailing . and , stripped (contract 5)."""
    out = []
    for m in NUMBER.finditer(unicodedata.normalize("NFKC", value)):
        tok = m.group(0).rstrip(".,")
        if tok:
            out.append(tok)
    return out

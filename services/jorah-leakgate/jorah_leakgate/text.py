"""Text matching for the leak gate: built-in rules, the denylist's rules, and the forms of a text that
OCR or speech can produce. Nothing here returns or logs the matched characters: a hit is a rule id,
a length and a line number (`Hit.hint`).

OCR reads `O` as `0`, `l` as `1`, puts spaces inside a long token and wraps it over two lines.
Speech gives "one zero zero dot six four". So each text is checked in several forms, and a
denylist `text` entry is compared folded: case, OCR look-alikes and every non-alphanumeric
character are ignored on both sides."""
import ipaddress
import re
from dataclasses import dataclass

# Characters OCR confuses, folded the same way on both sides. Folding both sides means it adds
# recall and only costs a false alarm when two values differ in look-alikes alone.
_FOLD = str.maketrans({"o": "0", "i": "1", "l": "1", "|": "1", "!": "1", "s": "5", "z": "2"})
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

_SPOKEN = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "dot": ".", "point": ".",
    "dash": "-", "hyphen": "-", "underscore": "_", "colon": ":", "slash": "/",
}


def fold(s: str) -> str:
    """Lower case, OCR look-alikes merged, everything but letters and digits dropped."""
    return _NON_ALNUM.sub("", s.lower().translate(_FOLD))


def spoken(s: str) -> str:
    """Number and punctuation words as characters, with the spaces between them dropped, so a key
    or an address read aloud ("one zero zero dot six four") becomes "100.64"."""
    out = []
    for tok in re.split(r"(\s+)", s):
        w = tok.strip(",;.").lower()
        out.append(_SPOKEN.get(w, tok))
    joined = re.sub(r"\s+", " ", "".join(out))
    # Drop the space between two characters that came from words, or from digits.
    return re.sub(r"(?<=[0-9.\-_:/]) (?=[0-9.\-_:/])", "", joined)


def forms(text: str, speech: bool = False) -> list:
    """The forms of one text that regex rules and gitleaks see, without duplicates:
    the text itself, its lines joined with nothing and each line joined with the next (a wrapped
    token), each line without spaces
    (OCR spacing inside a token) and, for speech, the spoken form."""
    lines = text.splitlines()
    pairs = "\n".join(a + b for a, b in zip(lines, lines[1:]))
    out = [text, "".join(lines), pairs, "\n".join(re.sub(r"\s+", "", ln) for ln in lines)]
    if speech:
        out.append(spoken(text))
    seen, uniq = set(), []
    for f in out:
        if f and f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq


@dataclass(frozen=True)
class Hit:
    rule: str
    length: int  # of the match, so Adam can tell a long key from a short id
    line: int    # 1-based line in the OCR text or transcript unit, 0 if folded across lines

    @property
    def hint(self) -> str:
        where = f"line {self.line}" if self.line else "across lines"
        return f"{self.length} chars, {where}"


def _line_of(text: str, start: int) -> int:
    return text.count("\n", 0, start) + 1


# --- built-in rules -----------------------------------------------------------------------------
# These need no private file. Values that are public or fake by definition pass.

_IPV4 = re.compile(r"(?<![\d.])(\d{1,3})[.,](\d{1,3})[.,](\d{1,3})[.,](\d{1,3})(?![\d])")
_TAILNET_HOST = re.compile(r"(?i)\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net\b")
_TAILNET_DEFAULT = re.compile(r"(?i)\btail[0-9a-f]{6}\b")
_TAILSCALE_V6 = re.compile(r"(?i)\bfd7a:115c:a1e0:")
_EMAIL = re.compile(r"(?i)\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b")

# RFC 5737 documentation ranges and RFC 2606 domains are fake by definition.
_DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
_PUBLIC_EMAILS = {"noreply@anthropic.com"}
_FAKE_DOMAINS = re.compile(r"(?i)@(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$")


def _ipv4_hits(text: str) -> list:
    hits = []
    for m in _IPV4.finditer(text):
        parts = [int(g) for g in m.groups()]
        if any(p > 255 for p in parts):
            continue
        ip = ipaddress.ip_address(".".join(map(str, parts)))
        if ip.is_loopback or ip.is_unspecified or any(ip in n for n in _DOC_NETS):
            continue
        if parts[0] == 255:  # a netmask, not a host
            continue
        hits.append(Hit("ipv4-address", len(m.group(0)), _line_of(text, m.start())))
    return hits


def builtin_hits(text: str) -> list:
    hits = _ipv4_hits(text)
    for rule, rx in (("tailnet-hostname", _TAILNET_HOST), ("tailnet-default-name", _TAILNET_DEFAULT),
                     ("tailscale-ipv6", _TAILSCALE_V6)):
        hits += [Hit(rule, len(m.group(0)), _line_of(text, m.start())) for m in rx.finditer(text)]
    for m in _EMAIL.finditer(text):
        v = m.group(0)
        if v.lower() in _PUBLIC_EMAILS or _FAKE_DOMAINS.search(v):
            continue
        hits.append(Hit("email-address", len(v), _line_of(text, m.start())))
    return hits


def scan(text: str, denylist, speech: bool = False) -> list:
    """Every hit in one text unit, from the built-in rules and the denylist, over all its forms.
    One hit per rule per unit: the gate reports where, not how often."""
    found = {}
    variants = forms(text, speech)
    for v in variants:
        for h in builtin_hits(v) + denylist.regex_hits(v):
            found.setdefault(h.rule, h)
    folded = fold("\n".join(variants))
    for h in denylist.text_hits(folded):
        found.setdefault(h.rule, h)
    return list(found.values())

"""The private denylist: Adam's own values (the tailnet name, IP addresses, account and user names,
chat ids, emails, key shapes) that must never be seen or heard in a video.

It lives outside the repo (`denylist_path` in the config, by default
`/etc/jorah-media/leak-denylist.txt`, owned by root, group `jorah-media`, mode 0640), so the
service can read it and nothing else can change it or read it. `denylist.example.txt` holds the
format with made-up values.

Format, one entry per line, `#` starts a comment line:

    <rule-id>  text   <value>     compared folded (case, OCR look-alikes, punctuation ignored)
    <rule-id>  regex  <pattern>   Python regex, on the text as OCR or speech gave it

Loading never puts a value in an error: problems name the line number only. Any problem makes
the whole list unusable, and the gate reports `unknown`, never `pass`."""
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from .text import Hit, fold

RULE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
MIN_FOLDED = 4  # a shorter text entry would match nearly every frame


class DenylistError(Exception):
    """The list can't be used. The message never contains an entry's value."""


@dataclass
class Denylist:
    texts: list = field(default_factory=list)    # (rule, folded value)
    regexes: list = field(default_factory=list)  # (rule, compiled)

    def __len__(self):
        return len(self.texts) + len(self.regexes)

    def text_hits(self, folded_text: str) -> list:
        return [Hit(rule, len(v), 0) for rule, v in self.texts if v in folded_text]

    def regex_hits(self, text: str) -> list:
        hits = []
        for rule, rx in self.regexes:
            m = rx.search(text)
            if m:
                hits.append(Hit(rule, len(m.group(0)), text.count("\n", 0, m.start()) + 1))
        return hits


def parse(content: str) -> Denylist:
    d = Denylist()
    for n, raw in enumerate(content.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) != 3:
            raise DenylistError(f"line {n}: needs a rule id, a kind and a value")
        rule, kind, value = parts
        if not RULE_ID.match(rule):
            raise DenylistError(f"line {n}: the rule id must be lower case letters, digits and -, "
                                "at most 40")
        if rule.startswith(("builtin-", "gitleaks-")):
            raise DenylistError(f"line {n}: rule ids starting builtin- or gitleaks- are reserved")
        if kind == "text":
            v = fold(value)
            if len(v) < MIN_FOLDED:
                raise DenylistError(f"line {n}: a text value needs at least {MIN_FOLDED} letters "
                                    "or digits, or it matches everything")
            d.texts.append((rule, v))
        elif kind == "regex":
            try:
                rx = re.compile(value)
            except re.error:
                raise DenylistError(f"line {n}: the regex does not compile") from None
            if rx.search(""):
                raise DenylistError(f"line {n}: the regex matches empty text")
            d.regexes.append((rule, rx))
        else:
            raise DenylistError(f"line {n}: the kind must be text or regex")
    if not len(d):
        raise DenylistError("the denylist has no entries")
    return d


def load(path, require_root: bool = True) -> Denylist:
    """Read and check the private denylist. Fails on a missing, linked, empty or unsafe file."""
    p = Path(path)
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        raise DenylistError(f"no denylist at {p}") from None
    except OSError as e:
        raise DenylistError(f"cannot stat the denylist: {type(e).__name__}") from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise DenylistError("the denylist is not a regular file (links are refused)")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise DenylistError("the denylist is writable by group or others; make it 0640 or 0600")
    if st.st_mode & stat.S_IROTH:
        raise DenylistError("the denylist is readable by others; make it 0640 or 0600")
    if require_root and st.st_uid != 0:
        raise DenylistError("the denylist is not owned by root, so the service could change it")
    try:
        content = p.read_text(encoding="utf-8")
    except PermissionError:
        raise DenylistError("the denylist is not readable by this user") from None
    except (OSError, UnicodeDecodeError) as e:
        raise DenylistError(f"cannot read the denylist: {type(e).__name__}") from None
    return parse(content)

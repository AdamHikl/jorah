"""Fakes and planted fixtures for the leak gate tests.

Every secret-shaped value is made up at run time, the way scripts/test-planted-secret.sh does it,
so nothing token-shaped is committed and `just secrets` stays clean."""
import os
import secrets
import shutil
import string
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from jorah_leakgate import config, denylist  # noqa: E402
from jorah_leakgate.leaks import LeaksError  # noqa: E402
from jorah_leakgate.media import OcrError  # noqa: E402

REPO = HERE.parents[2]


def alnum(n):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def hexs(n):
    return "".join(secrets.choice("0123456789abcdef") for _ in range(n))


def digits(n):
    return "".join(secrets.choice("123456789") for _ in range(n))


class Planted:
    """One set of made-up private values and the denylist that names them."""

    def __init__(self):
        # Letters only, so OCR look-alike folding is what's under test, not luck.
        self.tailnet = "plant" + "".join(secrets.choice("abcdefghjkmnpqrtuvwxy") for _ in range(6))
        self.chat_id = digits(10)
        self.user = "u" + "".join(secrets.choice("abcdefghjkmnpqrtuvwxy") for _ in range(7))
        self.ip = f"100.{64 + secrets.randbelow(60)}.{secrets.randbelow(250)}.{1 + secrets.randbelow(250)}"
        self.tailnet_host = f"box.tail{hexs(6)}.ts.net"
        self.anthropic = f"sk-ant-api03-{alnum(93)}AA"
        self.tailscale = f"tskey-auth-{alnum(30)}"

    def denylist_text(self):
        return (f"# planted\ntailnet-name text {self.tailnet}\ntelegram-chat text {self.chat_id}\n"
                f"pc-user text {self.user}\n")

    def values(self):
        return [self.tailnet, self.chat_id, self.user, self.ip, self.tailnet_host,
                self.anthropic, self.tailscale]


class FakeFrames:
    """frames: [(t, text, kind)]. The 'path' handed to OCR is the frame's index."""

    def __init__(self, frames, duration, canary_ok=True, fail_at=None):
        self.frames, self.dur = frames, duration
        self.canary_ok, self.fail_at = canary_ok, fail_at
        self.canary_word = None

    def duration(self, video):
        return self.dur

    def canary(self, word, path):
        self.canary_word = word if self.canary_ok else "nothing legible"

    def chunks(self, video, workdir, duration):
        yield [(t, ("frame", i), kind) for i, (t, _, kind) in enumerate(self.frames)]


class FakeOcr:
    name = "fake"

    def __init__(self, frames, broken=False, fail_frame=None):
        self.frames, self.broken, self.fail_frame = frames, broken, fail_frame

    def version(self):
        if self.broken:
            raise OcrError("tesseract is not installed or does not run")
        return "fake-ocr 1"

    def read(self, path):
        if isinstance(path, tuple):
            if path[1] == self.fail_frame:
                raise OcrError("tesseract exit 1")
            return self.frames.frames[path[1]][1]
        return self.frames.canary_word or ""


class FakeGitleaks:
    """Finds the Anthropic key prefix, as the real one would; or fails in a chosen way."""

    def __init__(self, mode="ok"):
        self.mode = mode
        self.seen = None

    def version(self):
        if self.mode == "missing":
            raise LeaksError("gitleaks is not installed or does not run")
        return "8.30.1"

    def scan(self, units):
        self.seen = units
        if self.mode == "canary-missed":
            raise LeaksError("gitleaks missed the planted canary; its binary or config is broken")
        return {k: ["anthropic-api-key"] for k, forms in units.items()
                if any("sk-ant-api03-" in f for f in forms)}


class Tmp:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="leakgate-test-"))

    def file(self, name, content, mode=0o600):
        p = self.dir / name
        p.write_text(content)
        os.chmod(p, mode)
        return p

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def cfg_for(tmp, denylist_path, **kw):
    over = {"denylist_path": str(denylist_path), "denylist_require_root": False,
            "tmp_dir": str(tmp.dir)}
    over.update(kw)
    return config.load(None, over)


def deps(frames, ocr=None, gitleaks=None, cfg=None):
    return {"frames": frames, "ocr": ocr or FakeOcr(frames), "gitleaks": gitleaks or FakeGitleaks(),
            "denylist": lambda: denylist.load(cfg.denylist_path, cfg.denylist_require_root)}

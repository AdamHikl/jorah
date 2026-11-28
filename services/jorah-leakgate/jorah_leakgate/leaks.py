"""gitleaks over the OCR and transcript text.

Each text unit (one frame, one transcript window) and each of its forms goes into its own file in a
private temp folder, and `gitleaks dir --redact` scans the folder once. Only each finding's
`RuleID` and `File` are read back: the report's `Match` and `Secret` fields are never used, and the
report is deleted with the folder.

A canary unit holding a key made up at run time goes in with every scan. If gitleaks doesn't find
it, gitleaks or its config is broken, and the gate is `unknown`."""
import json
import os
import secrets
import shutil
import string
import subprocess
import tempfile
from pathlib import Path

LEAK_EXIT = 3  # set with --exit-code, so a finding can't be confused with a gitleaks error
CANARY = "canary"


class LeaksError(Exception):
    pass


def canary_text() -> str:
    """A GitHub token shape, which gitleaks' default rules know. Made up here, never committed."""
    alphabet = string.ascii_letters + string.digits
    return "token = ghp_" + "".join(secrets.choice(alphabet) for _ in range(36)) + "\n"


class Gitleaks:
    def __init__(self, binary, config, timeout_s=600, tmp_root=None):
        self.binary, self.config, self.timeout_s = binary, config, timeout_s
        self.tmp_root = tmp_root

    def version(self) -> str:
        try:
            p = subprocess.run([self.binary, "version"], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            raise LeaksError("gitleaks is not installed or does not run") from None
        if p.returncode != 0:
            raise LeaksError("gitleaks version failed")
        return p.stdout.decode(errors="replace").strip()[:40]

    def scan(self, units: dict) -> dict:
        """{unit key: [text forms]} -> {unit key: sorted rule ids}. Raises LeaksError on any doubt."""
        if not Path(self.config).is_file():
            raise LeaksError("no gitleaks config at the configured path")
        work = tempfile.mkdtemp(prefix="leakgate-gl-", dir=self.tmp_root)
        try:
            os.chmod(work, 0o700)
            src = Path(work) / "units"
            src.mkdir()
            names = {}
            for i, (key, forms) in enumerate(list(units.items()) + [(CANARY, [canary_text()])]):
                for k, text in enumerate(forms):
                    name = f"u{i:06d}-{k}.txt"
                    (src / name).write_text(text, encoding="utf-8")
                    names[name] = key
            report = Path(work) / "report.json"
            cmd = [self.binary, "dir", str(src), "--config", str(self.config), "--redact",
                   "--no-banner", "--log-level", "error", "--report-format", "json",
                   "--report-path", str(report), "--exit-code", str(LEAK_EXIT)]
            try:
                p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                                   timeout=self.timeout_s)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise LeaksError(f"gitleaks failed: {type(e).__name__}") from None
            if p.returncode not in (0, LEAK_EXIT):
                raise LeaksError(f"gitleaks exit {p.returncode}")
            try:
                findings = json.loads(report.read_text())
            except (OSError, json.JSONDecodeError):
                raise LeaksError("gitleaks wrote no readable report") from None
            if not isinstance(findings, list):
                raise LeaksError("the gitleaks report is not a list")
            out = {}
            for f in findings:
                key = names.get(Path(str(f.get("File", ""))).name) if isinstance(f, dict) else None
                if key is None:
                    raise LeaksError("gitleaks reported a file the gate didn't write")
                out.setdefault(key, set()).add(str(f.get("RuleID", "unknown-rule"))[:60])
            if CANARY not in out:
                raise LeaksError("gitleaks missed the planted canary; its binary or config is broken")
            del out[CANARY]
            return {k: sorted(v) for k, v in out.items()}
        finally:
            shutil.rmtree(work, ignore_errors=True)

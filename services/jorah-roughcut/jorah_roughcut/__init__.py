"""Jorah transcript-driven rough-cut pipeline (ADR 0013, issue #27)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via a sibling temp file and os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json_atomic(path: Path, data) -> None:
    """Write JSON atomically via write_text_atomic."""
    write_text_atomic(path, json.dumps(data, indent=1, sort_keys=True) + "\n")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """Return hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while data := f.read(chunk):
            h.update(data)
    return h.hexdigest()


def sha256_json(data) -> str:
    """Return deterministic SHA-256 digest of JSON-serializable data."""
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def decode_output(raw: bytes | str | None) -> str:
    """Normalize subprocess stdout/stderr (bytes or str) to str."""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def default_run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """Default subprocess runner with stdin closed and output captured."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    kw.setdefault("capture_output", True)
    return subprocess.run(cmd, **kw)

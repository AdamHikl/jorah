"""One learning run at a time: a non-blocking flock on <state>/run.lock (plan 15 §3)."""
from __future__ import annotations

import contextlib
import fcntl
import os

import common


@contextlib.contextmanager
def held():
    """Yields True with the lock held, False if another run holds it."""
    d = common.state_dir()
    common.mkdir_private(d)
    fd = os.open(d / "run.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)

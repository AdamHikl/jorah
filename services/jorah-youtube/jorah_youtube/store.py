"""The private analytics store (issue #34, ADR 0013 point 8): SQLite on the PC, outside every repo.

Default path: ~/.local/share/jorah-youtube/analytics.sqlite (the jorah user's data folder), the
folder mode 700 and the file mode 600. The store refuses a path inside a git checkout or worktree,
so it can never be committed by accident.

Every number column is nullable. NULL means unknown (YouTube didn't give it, or the pull failed),
never zero. A failed pull is still recorded, as a run with its status, so a missing day shows as
unknown in diffs and reports instead of silently disappearing.
"""
import datetime as dt
import json
import os
import sqlite3
import stat
from pathlib import Path

DEFAULT_STORE = os.path.expanduser("~/.local/share/jorah-youtube/analytics.sqlite")

# Per-video numbers kept in each snapshot: (column, where it comes from).
COUNTERS = ("views", "likes", "comments")
METRICS = ("watch_minutes", "avg_view_duration_s", "avg_percentage_viewed", "subscribers_gained")
NUMBERS = ("public_views", "likes", "comments", "analytics_views") + METRICS

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT,
  taken_at TEXT NOT NULL,
  day TEXT NOT NULL,
  status TEXT NOT NULL,
  reason TEXT,
  videos_seen INTEGER
);
CREATE TABLE IF NOT EXISTS video_snapshots (
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  video_id TEXT NOT NULL,
  title TEXT,
  published TEXT,
  privacy TEXT,
  duration_s INTEGER,
  thumbnail_url TEXT,
  public_views INTEGER,
  likes INTEGER,
  comments INTEGER,
  analytics_views REAL,
  watch_minutes REAL,
  avg_view_duration_s REAL,
  avg_percentage_viewed REAL,
  subscribers_gained REAL,
  analytics_status TEXT NOT NULL,
  traffic_sources TEXT,
  PRIMARY KEY (run_id, video_id)
);
CREATE TABLE IF NOT EXISTS edl_links (
  video_id TEXT PRIMARY KEY,
  linked_at TEXT NOT NULL,
  edl_sha256 TEXT NOT NULL,
  segments TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
  video_id TEXT NOT NULL,
  milestone TEXT NOT NULL,
  built_at TEXT NOT NULL,
  body TEXT NOT NULL,
  PRIMARY KEY (video_id, milestone)
);
CREATE TABLE IF NOT EXISTS growth_notes (
  month TEXT PRIMARY KEY,
  built_at TEXT NOT NULL,
  body TEXT NOT NULL
);
"""


class StoreRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _inside_git(path):
    for parent in [path.parent, *path.parent.parents]:
        if (parent / ".git").exists():
            return True
    return False


def check_path(path):
    """Refuses a store inside a git checkout, a symlinked file, or a group/world-readable file."""
    p = Path(path).expanduser().absolute()
    if _inside_git(p):
        raise StoreRefused("the analytics store must live outside every git checkout")
    if p.is_symlink():
        raise StoreRefused("the analytics store must not be a symlink")
    if p.exists():
        mode = stat.S_IMODE(p.stat().st_mode)
        if mode & 0o077:
            raise StoreRefused("the analytics store must be mode 600")
    return p


def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


class Store:
    def __init__(self, path=DEFAULT_STORE):
        p = check_path(path)
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = not p.exists()
        if fresh:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        self.path = p
        self.db = sqlite3.connect(str(p))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # --- snapshots ---------------------------------------------------------------------------------

    def add_run(self, taken_at, status, reason=None, videos=()):
        """One snapshot run. `videos` are snapshot rows (dicts with the video_snapshots columns)."""
        with self.db:
            cur = self.db.execute("INSERT INTO runs (taken_at, day, status, reason, videos_seen) VALUES (?, ?, ?, ?, ?)",
                                  (taken_at.isoformat(), taken_at.date().isoformat(), status, reason, len(videos) if status == "ok" else None))
            run_id = cur.lastrowid
            for v in videos:
                self.db.execute(
                    "INSERT INTO video_snapshots (run_id, video_id, title, published, privacy, duration_s, thumbnail_url, public_views, likes, comments,"
                    " analytics_views, watch_minutes, avg_view_duration_s, avg_percentage_viewed, subscribers_gained, analytics_status, traffic_sources)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, v["video_id"], v.get("title"), v.get("published"), v.get("privacy"), v.get("duration_s"), v.get("thumbnail_url"),
                     v.get("public_views"), v.get("likes"), v.get("comments"), v.get("analytics_views"), v.get("watch_minutes"),
                     v.get("avg_view_duration_s"), v.get("avg_percentage_viewed"), v.get("subscribers_gained"), v.get("analytics_status", "unknown"),
                     json.dumps(v["traffic_sources"]) if v.get("traffic_sources") is not None else None))
        return run_id

    def runs(self, limit=60):
        return [dict(r) for r in self.db.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT ?", (limit,))]

    def run_videos(self, run_id):
        out = {}
        for r in self.db.execute("SELECT * FROM video_snapshots WHERE run_id = ?", (run_id,)):
            d = dict(r)
            d["traffic_sources"] = json.loads(d["traffic_sources"]) if d["traffic_sources"] else None
            out[d["video_id"]] = d
        return out

    def latest_two_runs(self):
        """The newest run and the one before it (either may have failed), newest first."""
        rows = self.runs(2)
        return rows + [None] * (2 - len(rows))

    def latest_video(self, video_id):
        r = self.db.execute("SELECT s.* FROM video_snapshots s JOIN runs r USING (run_id) WHERE s.video_id = ? AND r.status = 'ok'"
                            " ORDER BY s.run_id DESC LIMIT 1", (video_id,)).fetchone()
        return dict(r) if r else None

    def titles(self, video_id):
        """Distinct titles in the order they were first seen, with the day: shows title changes."""
        seen, out = set(), []
        for r in self.db.execute("SELECT s.title, r.day FROM video_snapshots s JOIN runs r USING (run_id) WHERE s.video_id = ? ORDER BY s.run_id", (video_id,)):
            if r["title"] and r["title"] not in seen:
                seen.add(r["title"])
                out.append({"title": r["title"], "first_seen": r["day"]})
        return out

    def known_videos(self):
        """Every video id with its newest known published time, from successful runs."""
        rows = self.db.execute("SELECT s.video_id, s.published, s.privacy, s.title FROM video_snapshots s JOIN runs r USING (run_id)"
                               " WHERE r.status = 'ok' AND s.run_id = (SELECT MAX(run_id) FROM video_snapshots s2 WHERE s2.video_id = s.video_id)")
        return [dict(r) for r in rows]

    # --- EDL links, reports, growth notes ---------------------------------------------------------

    def link_edl(self, video_id, edl_sha256, segments, at):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO edl_links VALUES (?, ?, ?, ?)", (video_id, at.isoformat(), edl_sha256, json.dumps(segments)))

    def edl(self, video_id):
        r = self.db.execute("SELECT * FROM edl_links WHERE video_id = ?", (video_id,)).fetchone()
        return {"edl_sha256": r["edl_sha256"], "segments": json.loads(r["segments"])} if r else None

    def save_report(self, report, at):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?)", (report["video_id"], report["milestone"], at.isoformat(), json.dumps(report)))

    def report(self, video_id, milestone):
        r = self.db.execute("SELECT body FROM reports WHERE video_id = ? AND milestone = ?", (video_id, milestone)).fetchone()
        return json.loads(r["body"]) if r else None

    def reports(self, milestone=None):
        q, args = "SELECT body FROM reports", ()
        if milestone:
            q, args = q + " WHERE milestone = ?", (milestone,)
        return [json.loads(r["body"]) for r in self.db.execute(q + " ORDER BY video_id, milestone", args)]

    def save_growth(self, month, body, at):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO growth_notes VALUES (?, ?, ?)", (month, at.isoformat(), json.dumps(body)))

    def growth(self, month):
        r = self.db.execute("SELECT body FROM growth_notes WHERE month = ?", (month,)).fetchone()
        return json.loads(r["body"]) if r else None

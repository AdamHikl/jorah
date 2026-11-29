"""The studio endpoint: HTTP on 127.0.0.1 only, every request with a bearer token.

Tailscale Serve (on Adam's yes, docs/runbooks/video-studio.md) puts it on the tailnet with HTTPS.
Funnel stays off. The token is never logged, and the log has no file contents.
"""
import hmac
import json
import re
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import Refused, Store

HOST = "127.0.0.1"
PORT = 43240
MAX_BODY = 256 * 1024
CHUNK = 256 * 1024
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")

ROUTES = [
    ("GET", re.compile(r"^/v1/projects$"), "list"),
    ("GET", re.compile(r"^/v1/projects/([a-z0-9-]+)$"), "bundle"),
    ("GET", re.compile(r"^/v1/projects/([a-z0-9-]+)/proxy/(c[0-9]{2})$"), "proxy"),
    ("GET", re.compile(r"^/v1/projects/([a-z0-9-]+)/pack/(thumbnail-[1-3]\.(?:jpg|jpeg|png))$"), "thumb"),
    ("PUT", re.compile(r"^/v1/projects/([a-z0-9-]+)/overrides$"), "overrides"),
    ("PUT", re.compile(r"^/v1/projects/([a-z0-9-]+)/notes$"), "notes"),
]


def load_token(path):
    """The token file must be Adam's alone (0600) and hold one token. → the token, or raises."""
    p = Path(path)
    mode = p.stat().st_mode & 0o777
    if mode & 0o077:
        raise SystemExit(f"{p} must be readable by its owner only (chmod 600)")
    t = p.read_text(encoding="ascii").strip()
    if not TOKEN.match(t):
        raise SystemExit(f"{p} doesn't hold a studio token (32..128 of A-Z a-z 0-9 - _)")
    return t


def parse_range(header, size):
    """`bytes=a-b` → (start, end) inclusive; None for no range; raises ValueError if unsatisfiable."""
    if not header:
        return None
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise ValueError("bad range")
    if m.group(1) == "":
        n = int(m.group(2))
        if n == 0:
            raise ValueError("empty suffix")
        return max(0, size - n), size - 1
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else size - 1
    if start >= size or end < start:
        raise ValueError("outside the file")
    return start, min(end, size - 1)


def make_handler(store, token):
    expected = f"Bearer {token}".encode()

    class Handler(BaseHTTPRequestHandler):
        server_version = "jorah-studiod"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # method, path and status only; never headers
            sys.stderr.write(f"{self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}\n")

        def _send(self, status, body=b"", ctype="application/json", headers=None):
            self.send_response(status)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, (json.dumps(obj) + "\n").encode())

        def _err(self, status, text):
            self.close_connection = True  # an unread body must not be parsed as the next request
            self._json(status, {"error": text})

        def _route(self):
            got = (self.headers.get("Authorization") or "").encode()
            if not hmac.compare_digest(got, expected):
                self._err(HTTPStatus.UNAUTHORIZED, "token required")
                return None
            path = self.path
            if "?" in path or "#" in path or "%" in path:
                self._err(HTTPStatus.BAD_REQUEST, "no query or escapes")
                return None
            for method, rx, name in ROUTES:
                m = rx.match(path)
                if m and method == self.command:
                    return name, m.groups()
            self._err(HTTPStatus.NOT_FOUND, "no such path")
            return None

        def do_GET(self):
            r = self._route()
            if not r:
                return
            name, args = r
            if name == "list":
                return self._json(HTTPStatus.OK, store.projects())
            if name == "bundle":
                b = store.bundle(args[0])
                return self._json(HTTPStatus.OK, b) if b else self._err(HTTPStatus.NOT_FOUND, "no such project")
            if name == "proxy":
                p = store.proxy_path(*args)
                return self._file(p, "video/mp4") if p else self._err(HTTPStatus.NOT_FOUND, "no proxy for this clip")
            if name == "thumb":
                p = store.thumbnail_path(*args)
                ctype = "image/png" if args[1].endswith(".png") else "image/jpeg"
                return self._file(p, ctype) if p else self._err(HTTPStatus.NOT_FOUND, "no such thumbnail")

        def do_PUT(self):
            r = self._route()
            if not r:
                return
            name, (slug,) = r
            try:
                n = int(self.headers.get("Content-Length") or "-1")
            except ValueError:
                n = -1
            if not (0 < n <= MAX_BODY):
                return self._err(HTTPStatus.REQUEST_ENTITY_TOO_LARGE if n > MAX_BODY else HTTPStatus.LENGTH_REQUIRED, "body size")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._err(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "JSON only")
            try:
                body = json.loads(self.rfile.read(n))
            except ValueError:
                return self._err(HTTPStatus.BAD_REQUEST, "not JSON")
            try:
                out = store.put_overrides(slug, body) if name == "overrides" else store.put_notes(slug, body)
            except Refused as e:
                return self._err(HTTPStatus.CONFLICT, str(e))
            self._json(HTTPStatus.OK, out)

        def do_POST(self):
            self._route() and self._err(HTTPStatus.METHOD_NOT_ALLOWED, "read and PUT only")

        do_DELETE = do_PATCH = do_POST

        def _file(self, path, ctype):
            size = path.stat().st_size
            try:
                rng = parse_range(self.headers.get("Range"), size)
            except ValueError:
                return self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, headers={"Content-Range": f"bytes */{size}"})
            start, end = rng if rng else (0, size - 1)
            length = end - start + 1 if size else 0
            self.send_response(HTTPStatus.PARTIAL_CONTENT if rng else HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(CHUNK, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return  # AVPlayer drops range requests it no longer needs
                    left -= len(chunk)

    return Handler


def serve(root, token, port=PORT):
    """Bound to loopback only; there is no option to bind anything else."""
    httpd = ThreadingHTTPServer((HOST, port), make_handler(Store(root), token))
    httpd.daemon_threads = True
    return httpd

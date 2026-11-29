"""jorah-studiod serve --root /srv/jorah-media --token-file ~/.config/jorah-studiod/token"""
import argparse
import sys
from pathlib import Path

from .server import PORT, load_token, serve


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jorah-studiod", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="serve the studio endpoint on 127.0.0.1")
    s.add_argument("--root", default="/srv/jorah-media")
    s.add_argument("--token-file", default=str(Path.home() / ".config" / "jorah-studiod" / "token"))
    s.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args(argv)
    if not Path(a.root).is_dir():
        print(f"no media root at {a.root}", file=sys.stderr)
        return 2
    httpd = serve(a.root, load_token(a.token_file), a.port)
    print(f"jorah-studiod on 127.0.0.1:{a.port}", file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0

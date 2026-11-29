"""Test helpers: put the service on sys.path and build small specs (640x360 keeps tests fast)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent


def small_spec(**over):
    s = {
        "version": 1, "width": 640, "height": 360, "fps": 10, "duration": 3,
        "background": "studio", "footer": ["LEFT", "RIGHT"],
        "overlays": [
            {"type": "title_card", "start": 0, "end": 1.2, "title": "Hello", "kicker": "K", "subtitle": "Sub"},
            {"type": "code_callout", "start": 1.2, "end": 2.4, "lines": ["$ ls", "# note", "OK done", "ERR x"],
             "caption": "Cap"},
            {"type": "lower_third", "start": 2.0, "end": 3, "name": "Adam", "role": "Builder"},
        ],
    }
    s.update(over)
    return s

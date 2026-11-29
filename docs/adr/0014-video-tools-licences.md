# ADR 0014: licences outside the allowlist for the video tools on the PC

**Decision:** accept these for personal use, and check them again before anything is published or
sold other than Adam's own videos. Adam, 2026-11-29: "Yes, accept them".

**Scope:** only the two root-owned venvs that `scripts/pc/install-video-tools.sh` builds on the PC,
from `services/jorah-roughcut/requirements.lock.txt` (`/opt/jorah-tools/roughcut`) and
`services/jorah-youtube/requirements.lock.txt` (`/opt/jorah-tools/youtube`). They're tools that run
on the PC; nothing of them is redistributed. `scripts/check-licenses.sh` accepts the two licences
below only for packages pinned in those two lock files that no other manifest uses, the robotics
bench's lock files aside (ADR 0003). The same package in any other manifest still needs an allowed
licence.

| Package | Licence | Where it comes from | Why it's acceptable |
|---|---|---|---|
| `typing_extensions` 4.16.0 | PSF-2.0 | PyPI `license_expression` | Permissive, Python's own licence (as in ADR 0003) |
| `cffi` 2.1.1 (needed by `cryptography`, for google-auth) | MIT-0 | PyPI `license_expression` | MIT without the attribution clause: more permissive than MIT |

**Declared licence allowed, bundled libraries listed here.** These two wheels declare an allowed
licence, so `config/licenses.tsv` records that one (as ADR 0001 does for `numpy`), but they carry
compiled libraries under other licences:

| Package | Declared | Bundled in the wheel |
|---|---|---|
| `av` 19.0.2 (PyAV, used by faster-whisper to decode audio) | BSD-3-Clause | FFmpeg (LGPL), gnutls (LGPL), gmp (LGPL or GPL), nettle (LGPL or GPL) |
| `ctranslate2` 4.9.0 (faster-whisper's inference engine) | MIT | libgomp, GPL-3.0-or-later WITH GCC-exception-3.1 |

Used unmodified, as libraries of a tool, without redistribution: LGPL and the GCC runtime exception
ask nothing of that use. The rendered videos are made by the system `ffmpeg`, not by these wheels.

**Not covered:** NVIDIA's CUDA wheels (the GPU path; separate yes, the lock has none and the
installer stops if one appears), and any Gateway plugin or other manifest.

**Re-check when:** either lock file changes (a new package or a licence change fails
`just licenses` until it's listed), or before anything other than Adam's own videos is published
or sold with these tools.

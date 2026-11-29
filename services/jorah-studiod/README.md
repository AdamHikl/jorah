# jorah-studiod

The PC endpoint for the HUD's Studio mode (#30). Python standard library only.

- Reads the media root: intake status, takes, rough-cut projects, gates, leak gate and pack.
- Serves 1080p proxies with range requests and pack thumbnails.
- Writes only Adam's hand edits: `edit/overrides.json` and `edit/notes.json`, after checks.
- Binds `127.0.0.1:43240` only. Every request needs `Authorization: Bearer <token>`.
- Approves nothing. Render, leak gate, pack and upload stay cards (ADR 0007).

Contract: `docs/contracts/jorah-studio-v1.md`. Install, token and Tailscale Serve (all on Adam's
yes): `docs/runbooks/video-studio.md`.

```bash
python3 -m unittest discover -s services/jorah-studiod/tests
```

```bash
python3 -I services/jorah-studiod/bin/jorah-studiod serve --root /srv/jorah-media --token-file /etc/jorah-media/studiod.token
```

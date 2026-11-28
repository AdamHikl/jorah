"""The YouTube sign-in and the token file (ADR 0013 point 7, issue #31).

Phase A holds read-only scopes only. The token file is the only secret: it is mode 600, owned by
the user running the CLI (jorah on the PC), read per call and never written back by a read. A token
that carries any scope outside READ_SCOPES is refused, so a phase B or C grant can't sneak in
through this file. Nothing here prints, logs or returns a token or a client secret.
"""
import json
import os
import stat
from pathlib import Path

READ_SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)


class TokenProblem(Exception):
    """status is "not_set_up" or "signed_out"; the message never holds file contents."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def check_private_file(path):
    """A regular file, not a link, owned by us, readable by us only. Raises TokenProblem."""
    p = Path(path)
    try:
        info = os.lstat(p)
    except FileNotFoundError:
        raise TokenProblem("not_set_up", "there is no YouTube sign-in yet: Adam runs jorah-youtube sign-in") from None
    except OSError:
        raise TokenProblem("not_set_up", "the YouTube token file can't be read") from None
    if not stat.S_ISREG(info.st_mode):
        raise TokenProblem("not_set_up", "the YouTube token file isn't a regular file")
    if info.st_mode & 0o077:
        raise TokenProblem("not_set_up", "the YouTube token file must be readable by its owner only (mode 600)")
    if info.st_uid != os.geteuid():
        raise TokenProblem("not_set_up", "the YouTube token file must belong to the user running Jorah")
    return p


def read_token(path):
    """The authorized-user info from the token file, checked. Raises TokenProblem."""
    p = check_private_file(path)
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raise TokenProblem("not_set_up", "the YouTube token file isn't valid JSON") from None
    if not isinstance(info, dict):
        raise TokenProblem("not_set_up", "the YouTube token file has an unexpected shape")
    for key in ("client_id", "client_secret", "refresh_token"):
        if not isinstance(info.get(key), str) or not info[key]:
            raise TokenProblem("signed_out", "the YouTube sign-in is incomplete: Adam runs jorah-youtube sign-in again")
    scopes = info.get("scopes")
    if isinstance(scopes, str):
        scopes = scopes.split()
    if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
        raise TokenProblem("signed_out", "the YouTube token doesn't say its scopes: Adam signs in again")
    extra = set(scopes) - set(READ_SCOPES)
    if extra:
        raise TokenProblem("not_set_up", "the YouTube token has more than read-only scopes; phase A refuses it")
    if set(scopes) != set(READ_SCOPES):
        raise TokenProblem("signed_out", "the YouTube token lacks a read-only scope: Adam signs in again")
    return info


def load_credentials(path):
    """google.oauth2.credentials.Credentials for READ_SCOPES. Imported here, so tests need no Google libraries."""
    info = read_token(path)
    from google.oauth2.credentials import Credentials  # noqa: PLC0415

    return Credentials.from_authorized_user_info(info, scopes=list(READ_SCOPES))


def inside_git_repo(path):
    """True if path or any parent holds a .git: the client JSON must stay outside every repo."""
    p = Path(path).resolve()
    for parent in (p, *p.parents):
        if (parent / ".git").exists():
            return True
    return False


def write_private(path, text):
    """Write text to path as mode 600 in a mode-700 folder, atomically, refusing to follow links."""
    p = Path(path)
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def sign_in(client_secrets, token_path, port=0, flow_factory=None, out=print):
    """Adam runs this in a Terminal attached to no agent. Opens nothing by itself: it prints Google's
    sign-in link, waits for the redirect on localhost, checks the granted scopes and saves the token.
    Returns 0 on success. The client JSON is never copied; Adam deletes it afterwards."""
    if inside_git_repo(client_secrets):
        out("Refused: the client JSON is inside a git repository. Move it outside every repo first.")
        return 2
    if inside_git_repo(token_path):
        out("Refused: the token path is inside a git repository.")
        return 2
    if flow_factory is None:
        from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: PLC0415

        flow_factory = InstalledAppFlow.from_client_secrets_file
    try:
        flow = flow_factory(str(client_secrets), scopes=list(READ_SCOPES))
        creds = flow.run_local_server(host="localhost", port=port, open_browser=False,
                                      authorization_prompt_message="Open this link in your browser and sign in with the channel's account:\n{url}",
                                      success_message="Signed in. You can close this tab.")
    except Exception as e:  # noqa: BLE001 - the message may hold a code or a secret; only the kind is shown
        out(f"The sign-in didn't finish ({type(e).__name__}). Nothing was saved.")
        return 1
    granted = set(getattr(creds, "granted_scopes", None) or getattr(creds, "scopes", None) or [])
    if granted != set(READ_SCOPES):
        out("Refused: Google granted different scopes than the two read-only ones. Nothing was saved.")
        return 1
    if not getattr(creds, "refresh_token", None):
        out("Refused: Google sent no refresh token. Remove Jorah's access at myaccount.google.com and try again.")
        return 1
    info = json.loads(creds.to_json())
    info["scopes"] = list(READ_SCOPES)
    write_private(token_path, json.dumps(info))
    out(f"Saved the read-only sign-in to {token_path} (mode 600).")
    out(f"Now delete the downloaded client JSON: rm {client_secrets}")
    return 0

"""Write a session snapshot and log the save.

Kitty runs this as a separate process, because a busy disk can block it for seconds. Only when
Kitty is about to exit does it call save() itself.
"""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic

from kitty.config import atomic_save
from kitty.utils import log_error

SAVED = b"saved"


def log(message):
    try:
        state = Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser() / "kitty-config"
        state.mkdir(parents=True, exist_ok=True)
        # At most two files of 200 kB, about 5,000 saves. Opened for each save, because Kitty and
        # its writer processes take turns to write and rotate it.
        handler = RotatingFileHandler(state / "session.log", maxBytes=200_000, backupCount=1)
    except (OSError, RuntimeError) as error:
        log_error(f"Kitty session saves are not logged: {error}")
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    handler.handle(logging.makeLogRecord({"msg": message}))
    handler.close()


def failure(error, action="save"):
    log_error(f"Kitty session {action} failed: {error}")
    # Only the reason: the full error can hold paths or the whole session.
    return f"failed: {getattr(error, 'strerror', None) or type(error).__name__}"


def save(session, path, triggers, start, blocked=None):
    """Save unless nothing changed. `blocked` is how many ms Kitty waited, if not for all of it."""
    result = "unchanged"
    try:
        path = Path(path)
        # Preserve the last usable layout when the final pane/window is closed.
        if not any(line.split(maxsplit=1)[:1] == ["launch"] for line in session.splitlines()):
            result = "kept, no panes left"
        elif not path.exists() or path.read_bytes() != session.encode():
            atomic_save(session.encode(), str(path))
            result = "written"
    except Exception as error:
        result = failure(error)
    note = "" if blocked is None else f", blocked Kitty for {float(blocked):.0f} ms"
    tabs = sum(line.startswith("new_tab") for line in session.splitlines())
    log(f"{triggers}: {result}, {tabs} tabs in {(monotonic() - float(start)) * 1000:.0f} ms{note}")
    return not result.startswith("failed")


if __name__ == "__main__":
    if save(sys.stdin.buffer.read().decode(), *sys.argv[1:]):
        sys.stdout.buffer.write(SAVED)

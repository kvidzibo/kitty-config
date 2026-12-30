"""Save shell-only sessions after layout changes and before Kitty's Quit action."""
import logging
import os
import runpy
from functools import wraps
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import perf_counter

from kitty.boss import Boss
from kitty.child import cached_process_data
from kitty.config import atomic_save
from kitty.constants import config_dir
from kitty.fast_data_types import add_timer
from kitty.utils import log_error

sanitize = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/kitty-session-shells.py")
)["sanitize"]
SESSION_PATH = Path(config_dir) / "main.session"
# A save blocks Kitty while it reads every process on the system, so the changes of these
# seconds share one. Only quitting and closing an OS window save sooner.
DELAY = 5
_pending = False
# What the next save is for. Panes that close with their OS window do not need one: see on_load().
_triggers = set()
CLOSING = "os-window-closing"
_tabs = None
_quitting = False


def _open_log():
    log = logging.getLogger("kitty-config.session")
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        state = Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser() / "kitty-config"
        state.mkdir(parents=True, exist_ok=True)
        # At most two files of 200 kB, about 5,000 saves.
        handler = RotatingFileHandler(state / "session.log", maxBytes=200_000, backupCount=1)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        log.addHandler(handler)
    except (OSError, RuntimeError) as error:
        log_error(f"Kitty session saves are not logged: {error}")
    return log


_log = _open_log()


def _save(boss):
    if boss.shutting_down:
        return
    start = perf_counter()
    result = "unchanged"
    try:
        # Without the cache, Kitty reads every process again for each pane.
        with cached_process_data():
            session = sanitize("\n".join(boss.serialize_state_as_session(str(SESSION_PATH))))
        # Preserve the last usable layout when the final pane/window is closed.
        if not any(line.split(maxsplit=1)[:1] == ["launch"] for line in session.splitlines()):
            result = "kept, no panes left"
        elif not SESSION_PATH.exists() or SESSION_PATH.read_text() != session:
            atomic_save(session.encode(), str(SESSION_PATH))
            result = "written"
    except Exception as error:
        log_error(f"Kitty session save failed: {error}")
        # Only the reason: the full error can hold paths or the whole session.
        result = f"failed: {getattr(error, 'strerror', None) or type(error).__name__}"
    _log.info("%s: %s in %.0f ms", ",".join(sorted(_triggers)), result, (perf_counter() - start) * 1000)
    # After a failure, closing the window tries again.
    if not result.startswith("failed"):
        _triggers.clear()


def _schedule(boss, trigger):
    global _pending
    if _quitting or boss.shutting_down:
        return
    _triggers.add(trigger)
    if _pending:
        return
    _pending = True

    def save_after_update(timer_id):
        global _pending
        _pending = False
        # Closing an OS window may have saved everything already.
        if _triggers and not _quitting:
            _save(boss)
            if _triggers:
                _triggers.add("retry")

    # Coalesce bursts and let removals/moves finish updating the layout first.
    add_timer(save_after_update, DELAY, False)


def on_resize(boss, window, data):
    _schedule(boss, "resize")


def on_close(boss, window, data):
    _schedule(boss, CLOSING if data.get("reason") in ("os_window", "quit") else "close")


def on_focus_change(boss, window, data):
    _schedule(boss, "focus")


def on_tab_bar_dirty(boss, window, data):
    """Save when tabs are added, removed, moved, renamed or switched, not for each icon frame."""
    global _tabs
    tabs = [(manager.active_tab and manager.active_tab.id, [(tab.id, tab.name) for tab in manager.tabs])
            for manager in boss.all_tab_managers]
    if tabs != _tabs:
        _tabs = tabs
        _schedule(boss, "tabs")


def on_cmd_startstop(boss, window, data):
    if not data["is_start"]:
        _schedule(boss, "command")


def on_load(boss, data):
    # Kitty calls on_quit only for its Quit action. When the desktop closes the window or a
    # signal ends Kitty, this is the last call that still sees the whole layout.
    original = Boss.on_os_window_closed
    if getattr(original, "saves_session", False):
        return

    @wraps(original)
    def on_os_window_closed(self, *args, **kwargs):
        if _triggers - {CLOSING} and not _quitting:
            _triggers.add(CLOSING)
            _save(self)
        return original(self, *args, **kwargs)

    on_os_window_closed.saves_session = True
    Boss.on_os_window_closed = on_os_window_closed


def on_quit(boss, window, data):
    global _quitting
    if data["confirmed"]:
        _triggers.add("quit")
        _save(boss)
        # Do not replace the complete snapshot with teardown's shrinking layout.
        _quitting = True

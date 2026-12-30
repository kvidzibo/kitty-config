"""Save shell-only sessions after layout changes and before Kitty's Quit action."""
import runpy
from functools import wraps
from pathlib import Path

from kitty.boss import Boss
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
# A change waits for that save. Closing an OS window does not count: see on_load().
_unsaved = False
_tabs = None
_quitting = False


def _save(boss):
    global _unsaved
    if boss.shutting_down:
        return
    try:
        session = sanitize("\n".join(boss.serialize_state_as_session(str(SESSION_PATH))))
        # Preserve the last usable layout when the final pane/window is closed.
        if (any(line.split(maxsplit=1)[:1] == ["launch"] for line in session.splitlines())
                and not (SESSION_PATH.exists() and SESSION_PATH.read_text() == session)):
            atomic_save(session.encode(), str(SESSION_PATH))
        # After a failure, closing the window tries again.
        _unsaved = False
    except Exception as error:
        log_error(f"Kitty session save failed: {error}")


def _schedule(boss, window, data):
    global _pending, _unsaved
    if _quitting or boss.shutting_down:
        return
    if data.get("reason") not in ("os_window", "quit"):
        _unsaved = True
    if _pending:
        return
    _pending = True

    def save_after_update(timer_id):
        global _pending
        _pending = False
        if not _quitting:
            _save(boss)

    # Coalesce bursts and let removals/moves finish updating the layout first.
    add_timer(save_after_update, DELAY, False)


on_resize = _schedule
on_close = _schedule
on_focus_change = _schedule


def on_tab_bar_dirty(boss, window, data):
    """Save when tabs are added, removed, moved, renamed or switched, not for each icon frame."""
    global _tabs
    tabs = [(manager.active_tab and manager.active_tab.id, [(tab.id, tab.name) for tab in manager.tabs])
            for manager in boss.all_tab_managers]
    if tabs != _tabs:
        _tabs = tabs
        _schedule(boss, window, data)


def on_cmd_startstop(boss, window, data):
    if not data["is_start"]:
        _schedule(boss, window, data)


def on_load(boss, data):
    # Kitty calls on_quit only for its Quit action. When the desktop closes the window or a
    # signal ends Kitty, this is the last call that still sees the whole layout.
    original = Boss.on_os_window_closed
    if getattr(original, "saves_session", False):
        return

    @wraps(original)
    def on_os_window_closed(self, *args, **kwargs):
        if _unsaved and not _quitting:
            _save(self)
        return original(self, *args, **kwargs)

    on_os_window_closed.saves_session = True
    Boss.on_os_window_closed = on_os_window_closed


def on_quit(boss, window, data):
    global _quitting
    if data["confirmed"]:
        _save(boss)
        # Do not replace the complete snapshot with teardown's shrinking layout.
        _quitting = True

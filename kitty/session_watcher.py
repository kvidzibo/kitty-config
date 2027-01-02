"""Save shell-only sessions after layout changes and before Kitty's Quit action."""
import os
import runpy
import subprocess
from collections import defaultdict
from functools import wraps
from pathlib import Path
from time import localtime, monotonic, strftime

from kitty.boss import Boss
from kitty.child import cached_process_data, process_data_cache
from kitty.constants import config_dir, kitty_exe
from kitty.fast_data_types import add_timer, get_options
from kitty.session import parse_save_as_options_spec_args, parse_session

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
WRITER = str(SCRIPTS / "kitty-session-write.py")
sanitize = runpy.run_path(str(SCRIPTS / "kitty-session-shells.py"))["sanitize"]
writer = runpy.run_path(WRITER)
SESSION_PATH = Path(config_dir) / "main.session"
# Previews cannot be restored, and must not replace the layout when only they are left open.
PANES = "--match=not var:kitty_image_preview=1"
# The changes of these seconds share one save. Only quitting and closing an OS window save sooner.
DELAY = 5
# Also save this often, for changes without an event, such as a directory changed by a program.
PERIOD = 300
# How often to check whether a helper process is done. Kitty holds Python's global lock while it
# waits for events, so a thread would not run. Kitty's own callback for processes can miss the
# exit of a short one.
POLL = 0.05
_pending = False
# What the next save is for. Panes that close with their OS window do not need one: see on_load().
_triggers = set()
CLOSING = "os-window-closing"
# The writer process, its output and what it saves for.
_writing = None
_tabs = None
_quitting = False
# Whether the session file is still the one that Kitty could not read at startup.
_unreadable = False


def _start(command, data=b""):
    """Start a process on files in memory, so that neither side waits for the other."""
    output = open(os.memfd_create("kitty-session"), "w+b")
    with open(os.memfd_create("kitty-session"), "w+b") as stdin:
        stdin.write(data)
        stdin.seek(0)
        return subprocess.Popen(command, stdin=stdin, stdout=output), output


def _result(process, output):
    process.wait()
    with output:
        output.seek(0)
        return output.read()


def _when_done(process, callback):
    def check(_timer_id):
        if process.poll() is None:
            add_timer(check, POLL, False)
        else:
            callback()

    add_timer(check, POLL, False)


def _process_groups(listing):
    """Kitty's map of process groups, from the output of `ps`."""
    groups = defaultdict(list)
    for line in listing.splitlines():
        group, pid = line.split()
        groups[int(group)].append(int(pid))
    return groups


def _keep_unreadable():
    """Move the file away, so that the next save cannot replace it. If that fails, so does the save."""
    global _unreadable
    if _unreadable and SESSION_PATH.exists():
        changed = strftime("%Y%m%d-%H%M%S", localtime(SESSION_PATH.stat().st_mtime))
        kept = first = SESSION_PATH.with_name(f"{SESSION_PATH.name}.invalid-{changed}")
        number = 1
        while kept.exists():
            number += 1
            kept = first.with_name(f"{first.name}-{number}")
        SESSION_PATH.rename(kept)
        writer["log"](f"kept the unreadable layout as {kept.name}")
    _unreadable = False


def _snapshot(boss, groups=None):
    _keep_unreadable()
    # With the cache, Kitty reads every process on the system once instead of for each pane, and
    # not at all when the process groups are already known.
    with cached_process_data():
        process_data_cache.cached_result = groups
        options, _ = parse_save_as_options_spec_args([PANES])
        return sanitize("\n".join(boss.serialize_state_as_session(str(SESSION_PATH), options)))


def _names(triggers):
    return ",".join(sorted(triggers))


def _failed(error, start):
    writer["log"](f"{_names(_triggers)}: {writer['failure'](error)} in {(monotonic() - start) * 1000:.0f} ms")
    # Closing the window tries again.
    _triggers.add("retry")


def _finish_writing():
    global _writing
    if _writing is None:
        return
    process, output, triggers = _writing
    _writing = None
    start = monotonic()
    running = process.poll() is None
    if _result(process, output) != writer["SAVED"]:
        _triggers.update(triggers, ("retry",))
    if running:
        writer["log"](f"waited for the previous save, blocked Kitty for {(monotonic() - start) * 1000:.0f} ms")


def _save_now(boss):
    """Save before returning, because Kitty is about to exit."""
    start = monotonic()
    # An older snapshot must not replace this one.
    _finish_writing()
    try:
        session = _snapshot(boss)
    except Exception as error:
        _failed(error, start)
        return
    if writer["save"](session, SESSION_PATH, _names(_triggers), start):
        _triggers.clear()
    else:
        _triggers.add("retry")


def _save_in_background(boss):
    """Let other processes read the process list and write the file, while Kitty keeps running."""
    start = monotonic()

    def done():
        global _pending
        # A failed save waits for the next change, which may have come while it was running.
        changed = bool(_triggers)
        _finish_writing()
        _pending = False
        if changed:
            _arm(boss)

    def write(scan=None):
        global _pending, _writing
        resumed = monotonic()
        # Closing an OS window may have saved everything already.
        if not _triggers or _quitting or boss.shutting_down:
            _pending = False
            return
        try:
            # Without the list, Kitty reads the processes itself.
            groups = _process_groups(_result(*scan)) if scan else None
            data = _snapshot(boss, groups or None).encode()
            blocked = (scanning - start + monotonic() - resumed) * 1000
            command = [kitty_exe(), "+launch", WRITER, str(SESSION_PATH), _names(_triggers), str(start), str(blocked)]
            _writing = *_start(command, data), frozenset(_triggers)
        except OSError:
            # No process can be started, so Kitty has to save itself.
            _pending = False
            _save_now(boss)
            return
        except Exception as error:
            _pending = False
            _failed(error, start)
            return
        _triggers.clear()
        _when_done(_writing[0], done)

    try:
        scan = _start(["ps", "-eo", "pgrp=,pid="])
    except OSError:
        scan = None
    scanning = monotonic()
    if scan:
        _when_done(scan[0], lambda: write(scan))
    else:
        write()


def _arm(boss):
    global _pending
    _pending = True

    def save_after_update(_timer_id):
        global _pending
        if _triggers and not _quitting and not boss.shutting_down:
            _save_in_background(boss)
        else:
            _pending = False

    # Coalesce bursts and let removals/moves finish updating the layout first.
    add_timer(save_after_update, DELAY, False)


def _schedule(boss, trigger):
    if _quitting or boss.shutting_down:
        return
    _triggers.add(trigger)
    if not _pending:
        _arm(boss)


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


def _check_restore():
    """Log how many tabs Kitty restored, or that it could not read the file."""
    global _unreadable
    try:
        sessions = parse_session(SESSION_PATH.read_text(), get_options(), session_path=str(SESSION_PATH))
        result = f"{sum(len(session.tabs) for session in sessions)} tabs"
    except FileNotFoundError:
        result = "no saved layout"
    except Exception as error:
        _unreadable = SESSION_PATH.is_file()
        result = writer["failure"](error, "restore")
    writer["log"](f"restore: {result}")


def on_load(boss, data):
    # Kitty calls on_quit only for its Quit action. When the desktop closes the window or a
    # signal ends Kitty, this is the last call that still sees the whole layout.
    original = Boss.on_os_window_closed
    if getattr(original, "saves_session", False):
        return
    _check_restore()
    add_timer(lambda _timer_id: _schedule(boss, "periodic"), PERIOD, True)

    @wraps(original)
    def on_os_window_closed(self, *args, **kwargs):
        if not _quitting and not self.shutting_down:
            # If a save still being written fails, this is the last chance to repeat it.
            _finish_writing()
            if _triggers - {CLOSING}:
                _triggers.add(CLOSING)
                _save_now(self)
        return original(self, *args, **kwargs)

    on_os_window_closed.saves_session = True
    Boss.on_os_window_closed = on_os_window_closed


def on_quit(boss, window, data):
    global _quitting
    if data["confirmed"]:
        _triggers.add("quit")
        if not boss.shutting_down:
            _save_now(boss)
        # Do not replace the complete snapshot with teardown's shrinking layout.
        _quitting = True

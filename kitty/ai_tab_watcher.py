"""Keep an [AI] tab at the top of the main OS window: reopen, rename and move it back."""
import runpy
from pathlib import Path

from kitty.fast_data_types import add_timer
from kitty.tabs import SpecialWindow

_session = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/kitty-session-shells.py")
)
TITLE, DIRECTORY = _session["AI_TITLE"], _session["AI_DIRECTORY"]
alerts = _session["alerts"]
_pending = False
_window_id = _tab_id = None


def _ensure(boss):
    global _window_id, _tab_id
    if boss.shutting_down or boss.is_quitting or not boss.os_window_map:
        return
    if _window_id is None:
        _window_id = min(boss.os_window_map)
    # Other OS windows, such as image previews, never get the tab.
    manager = boss.os_window_map.get(_window_id)
    if manager is None or not manager.tabs:
        return
    active = manager.active_tab
    tab = (next((tab for tab in manager.tabs if tab.id == _tab_id), None)
           or next((tab for tab in manager.tabs if tab.name == TITLE), None))
    if tab is None:
        tab = manager.new_tab(SpecialWindow(None, cwd=DIRECTORY), location="first", title=TITLE)
        manager.set_active_tab(active)
    _tab_id = tab.id
    if tab.name != TITLE:
        tab.set_title(TITLE)
    index = manager.tabs.index(tab)
    # Pinote's alerts tab may precede it: kitty_tab_spinner.py puts the two in the chosen order.
    first = next(i for i, other in enumerate(manager.tabs) if other is tab or not alerts(other))
    if index != first:
        # Step by step, so the other tabs keep their order.
        for i in range(index, first, -1):
            manager.swap_tabs(i, i - 1)
        manager.set_active_tab(active)


def on_tab_bar_dirty(boss, window, data):
    global _pending
    if _pending:
        return
    _pending = True

    def ensure_after_update(timer_id):
        global _pending
        try:
            _ensure(boss)
        finally:
            _pending = False

    # Let Kitty finish adding, moving or removing tabs first.
    add_timer(ensure_after_update, 0, False)

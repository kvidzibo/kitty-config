"""Status icons, project tags, task IDs and working times for Kitty's tabs, their summary
and order, and the settings button."""

from collections import Counter
from functools import wraps
import json
from pathlib import Path
import re
import runpy
from time import monotonic
from weakref import WeakKeyDictionary, WeakSet

from kitty.fast_data_types import add_timer, get_boss, get_options, remove_timer, wcswidth
from kitty.progress import ProgressState

# A pie that fills clockwise, then empties clockwise. Filling: Material Design
# circle slices 1-8, Nerd Font icons as large as the git logo, which Braille
# dots cannot be. Emptying: their mirror images, seven to one eighths left,
# from fonts/KittyTabPie.ttf (see symbol_map in kitty.conf).
FRAMES = "".join(map(chr, [*range(0xF0A9E, 0xF0AA6), *range(0x100006, 0xFFFFF, -1)]))
# Codex's native title refreshes its spinner while the TUI is working.
CODEX_WORKING = re.compile(r"^codex [⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏] Working(?: \||$)")
# Values: working, waiting for a job, unread completion, or expiry time for an active completion.
STATES = WeakKeyDictionary()
# The turn's finished working seconds, and when its current run started (None when idle).
WORKED = WeakKeyDictionary()
# Pi stops briefly within a turn, to compact or before a retry. Work resumed within this many
# seconds continues the turn.
TURN_GAP = 5
# When the agent last stopped; missing while it works and before its first run.
STOPPED = WeakKeyDictionary()
# A leading "[project]" tag, shown on the status line.
TAG = re.compile(r"(\[[^\]]+\])\s*(.*)", re.DOTALL)
# A `pinote_task` value; any program can set it, so keep it short enough to fit.
TASK = re.compile(r"[0-9]{1,7}")
# Pinote's `pinote_pr` user variable, most urgent first. One Nerd Font icon
# (Material Design git logo); its colour tells the states apart.
PR_ICON = "\U000f02a2"
# Material Design bold check, as large as the git logo, which ✓ cannot be.
DONE_ICON = "\U000f0e1e"
# Clocks from one to twelve, as large as the pie. Each face lasts half a second, so the
# hand moves far slower than the pie.
JOB_FRAMES = "".join(chr(code) * 4 for code in range(0xF144B, 0xF1457))
PR_COLORS = {
    "failing": "_e06c75",
    "pending": "_e5c07b",
    "passing": "_98c379",
    "merged": "_c678dd",
    # No current status (not checked yet, outdated or unavailable), or closed.
    "unknown": "_5c6370",
    "closed": "_5c6370",
}
# Codicons settings gear, the largest gear in the Nerd Font. The button spans the
# icon's two cells and the gap after it.
SETTINGS_ICON = "\ueb51"
SETTINGS_WIDTH = 3
# Each tab's current icon as (frames, colour); idle tabs have none.
ICONS = WeakKeyDictionary()
# Tabs to redraw at the next frame, and the one timer for it as (ID, due time).
ANIMATED = WeakSet()
NEXT_FRAME = None
# The summary's order; statuses that look the same are counted together.
SUMMARY = [(FRAMES, "_e5c07b"), (JOB_FRAMES, "_61afef"), (DONE_ICON, "_98c379"),
           *((PR_ICON, color) for color in dict.fromkeys(PR_COLORS.values()))]
# Sorting by status puts what needs you first, so running jobs and working tabs follow the others.
STATUS_ORDER = [*SUMMARY[2:], SUMMARY[1], SUMMARY[0]]
# Each tab's place in that order, and when its agent stopped, as last used for sorting.
RANKS = WeakKeyDictionary()
# The title of the tab that kitty/ai_tab_watcher.py keeps at the top, and what Pinote's alerts tab reports.
_session = runpy.run_path(str(Path(__file__).resolve().parent / "scripts/kitty-session-shells.py"))
AI_TITLE, alerts = _session["AI_TITLE"], _session["alerts"]
# Material Design robot: the alerts tab without a "[tag]" of its own.
ALERTS_ICON = "\U000f06a9"
# The settings window's choices.
SETTINGS = {"sort_tabs": "manual", "pinned_tabs": ["alerts", "ai"], "questions_on_top": False}


def draw_title(data):
    """The whole title: project tag, working time, task ID and status icon, then the rest."""
    title = data["title"]
    # Only the sidebar allows several lines.
    sidebar = get_options().tab_title_max_lines > 1
    tab = get_boss().tab_for_id(data["tab_id"])
    if tab is None:
        return title if sidebar else f"   {title} "
    icon = draw_status(data, tab)
    time = worked_time(tab)
    tag, rest = split_title(title)
    task = task_id(tab)
    if (alert := alerts(tab)) is not None:
        queued, working = alert
        tag = (tag or f"{ALERTS_ICON} ") + (f" +{queued}" if int(queued) else "")
        task = f"#{working}" if working else ""
    task_width = len(task) + 1 if task else 0
    width = wcswidth(time)
    fmt = data["fmt"]
    fg = fmt.fg
    if task:
        # In the icon's colour; grey without an icon or a current status.
        color = ICONS.get(tab, ("", "_7d8592"))[1]
        task = f"{getattr(fg, '_7d8592' if color == '_5c6370' else color)}{task}{fg.tab}"
    if time:
        color = fg._e5c07b if STATES.get(tab) == "working" else fg._7d8592
        time = f"{color}{fmt.italic}{time}{fmt.noitalic}{fg.tab}"
    if not sidebar:
        return f" {icon}{' '.join(filter(None, (task, tag, time, rest)))} "
    if not tag and not task and not time and not icon.strip():
        return title
    # The tag starts the line; the time, task ID and two-cell icon end it. Shorten
    # a long tag so they stay on the line.
    room = data["max_title_length"] - 3 - (width + 1 if time else 0) - task_width
    if wcswidth(tag) > room:
        while tag and wcswidth(tag) >= room:
            tag = tag[:-1]
        tag += "…"
    status = (tag + " " * (room - wcswidth(tag) + 1) + (f"{time} " if time else "")
              + (f"{task} " if task else "") + icon)
    return f"{status}\n{rest}" if rest else status


def split_title(title):
    """The leading "[project]" tag, empty without one, and the rest."""
    match = TAG.fullmatch(title)
    return match.groups() if match else ("", title)


def task_id(tab):
    """The Pinote task as #123, the focused pane's first; empty without one."""
    for window in sorted(tab, key=lambda window: window is not tab.active_window):
        task = window.user_vars.get("pinote_task") or ""
        if TASK.fullmatch(task):
            return f"#{task}"
    return ""


def worked_time(tab):
    """The latest turn's working time as 0:01, 12:05 or 1:24:05; empty under a second."""
    total, started = WORKED.get(tab, (0, None))
    if started is not None:
        total += monotonic() - started
    if total < 1:
        return ""
    minutes, seconds = divmod(int(total), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02}:{seconds:02}"
    return f"{minutes}:{seconds:02}"


def draw_status(data, tab):
    """Update the tab's state; return its fixed-width icon."""
    manager = tab.tab_manager_ref()
    active = manager is not None and manager.active_tab is tab
    reported = any(window.progress.state is ProgressState.indeterminate for window in tab)
    busy = reported or any(CODEX_WORKING.match(window.title) for window in tab)
    # The agent is done, but a job it started is still running.
    waiting = any(window.progress.state is ProgressState.paused for window in tab)
    previous = STATES.get(tab)
    now = monotonic()
    total, started = WORKED.get(tab, (0, None))
    if busy and started is None:
        stopped = STOPPED.pop(tab, None)
        same_turn = stopped is not None and now - stopped < TURN_GAP
        WORKED[tab] = total if same_turn else 0, now
    elif not busy and started is not None:
        WORKED[tab] = total + now - started, None
        STOPPED[tab] = now
    if busy:
        STATES[tab] = "working"
        symbol = FRAMES
        color = "_e5c07b"
        # Codex's title changes already redraw its frames.
        if reported:
            animate(tab, 8, now)
    elif waiting:
        STATES[tab] = "waiting"
        symbol = JOB_FRAMES
        color = "_61afef"
        animate(tab, 2, now)
    else:
        if previous in ("working", "waiting"):
            if active:
                STATES[tab] = now + 2
                tab_id = data["tab_id"]

                def expire(_timer_id):
                    current = get_boss().tab_for_id(tab_id)
                    if current is not None:
                        current.mark_tab_bar_dirty()

                add_timer(expire, 2.05, False)
            else:
                STATES[tab] = "unread"
        elif previous == "unread" and active:
            STATES.pop(tab, None)
        state = STATES.get(tab)
        if isinstance(state, (int, float)) and now >= state:
            STATES.pop(tab, None)
            state = None
        # Idle: the most urgent PR status of any pane outranks the completion check.
        prs = {window.user_vars.get("pinote_pr") for window in tab}
        status = next((name for name in PR_COLORS if name in prs), None)
        if status is not None:
            symbol, color = PR_ICON, PR_COLORS[status]
        elif state is None:
            ICONS.pop(tab, None)
            return "  "
        else:
            symbol = DONE_ICON
            color = "_98c379"
    ICONS[tab] = symbol, color
    fg = data["fmt"].fg
    return f"{getattr(fg, color)}{frame(symbol, now)}{fg.tab} "


def animate(tab, rate, now):
    """Redraw the tab bar at the icon's next frame, `rate` of which start each second.

    That redraw asks for the following frame, so the timer stops when no icon is animated, and
    after a config reload, which stops drawing with this copy of the file.
    """
    global NEXT_FRAME
    ANIMATED.add(tab)
    due = (int(now * rate) + 1) / rate
    if NEXT_FRAME is not None:
        timer, current = NEXT_FRAME
        if current <= due:
            return
        remove_timer(timer)

    def redraw(_timer_id):
        global NEXT_FRAME
        NEXT_FRAME = None
        tabs = list(ANIMATED)
        ANIMATED.clear()
        for animated in tabs:
            animated.mark_tab_bar_dirty()

    NEXT_FRAME = add_timer(redraw, due - now, False), due


def frame(symbol, now):
    """The current frame of an animated icon; other icons have a single one."""
    return symbol[int(now * 8) % len(symbol)]


def tag_key(tab):
    tag, _ = split_title(tab.effective_title)
    # Tabs without a tag go last. The brackets would put "api-client" before "api".
    return not tag, tag[1:-1].casefold()


def added_key(tab):
    """Pinote numbers tasks as they are added; tabs without a task go last."""
    task = task_id(tab)
    return not task, int(task[1:] or 0)


def rank(tab):
    """The tab's place in STATUS_ORDER and when its agent stopped; tabs without either go last."""
    manager = tab.tab_manager_ref()
    # The active tab's own changes wait until you leave it: opening a tab clears its check,
    # which would move it away from the pointer.
    if tab not in RANKS or manager is None or manager.active_tab is not tab:
        icon = ICONS.get(tab)
        RANKS[tab] = (STATUS_ORDER.index(icon) if icon else len(STATUS_ORDER),
                      STOPPED.get(tab, float("inf")))
    return RANKS[tab]


# Tabs with equal keys keep their order, so you can still arrange those by hand.
SORTS = {
    "tag": tag_key,
    "status": lambda tab: rank(tab)[0],
    "title": lambda tab: split_title(tab.effective_title)[1].casefold(),
    "opened": lambda tab: tab.id,
    "added": added_key,
    "waiting": lambda tab: rank(tab)[1],
}


def valid_sort(value):
    """Manual or up to two distinct orders, e.g. 'tag,opened:desc'."""
    if not isinstance(value, str):
        return False
    if value == "manual":
        return True
    keys = [part.removesuffix(":desc") for part in value.split(",")]
    return len(keys) == len(set(keys)) <= 2 and all(key in SORTS for key in keys)


def valid_pinned(value):
    """Both pinned tabs, in either order."""
    return value in (["alerts", "ai"], ["ai", "alerts"])


def sorted_tabs(manager):
    """The pinned tabs, then questions if chosen, then the others, each in the chosen order."""
    rest = list(manager.tabs)
    pinned = {}
    alerts_tab = next((tab for tab in rest if alerts(tab)), None)
    if alerts_tab is not None:
        rest.remove(alerts_tab)
        pinned["alerts"] = alerts_tab
    # Only at the top, where kitty/ai_tab_watcher.py keeps it: any other tab can have this name.
    # As there, further alerts tabs do not count.
    ai_tab = next((tab for tab in rest if not alerts(tab)), None)
    if ai_tab is not None and ai_tab.name == AI_TITLE:
        rest.remove(ai_tab)
        pinned["ai"] = ai_tab
    order = SETTINGS["sort_tabs"]
    # Stable sorts, secondary first, let each key have its own direction.
    for part in reversed(order.split(",") if order != "manual" else []):
        rest.sort(key=SORTS[part.removesuffix(":desc")], reverse=part.endswith(":desc"))
    if SETTINGS["questions_on_top"]:
        rest.sort(key=lambda tab: not tab.effective_title.rstrip().endswith("?"))
    return [pinned[name] for name in SETTINGS["pinned_tabs"] if name in pinned] + rest


def sort_tabs(manager):
    tabs, active = sorted_tabs(manager), manager.active_tab
    if active is None or tabs == manager.tabs:
        return
    manager.apply_tab_ordering([tab.id for tab in tabs])
    # As Kitty does after a tab drag: the active tab is still an index in the old order.
    manager._set_active_tab(tabs.index(active), store_in_history=False)
    manager.mark_tab_bar_dirty()


def summary_parts(tabs, columns):
    """The tab count, then (icon, colour, count) per status and the gap between them."""
    counts = Counter(ICONS[tab] for tab in tabs if tab in ICONS)
    parts = [(*icon, str(counts[icon])) for icon in SUMMARY if counts[icon]]
    total = len(tabs)
    # A narrow sidebar first loses the word and spacing, then the last statuses.
    while True:
        for label, gap in ((f"{total} tab{'s' * (total != 1)}", 2), (str(total), 1)):
            if len(label) + sum(gap + 2 + len(count) for *_, count in parts) <= columns:
                return label, parts, gap
        if not parts:
            return str(total)[:columns], parts, gap
        parts.pop()


def draw_summary(bar, data):
    """Draw the settings button and summary on the sidebar's last two rows, if the tabs leave them free."""
    from kitty.tab_bar import as_rgb

    bar.settings_button = False
    screen, extents = bar.screen, bar.tab_extents
    # Also keep a blank row below the last tab.
    if not extents or len(extents) < len(data) or extents[-1].y.end >= screen.lines - 3:
        return
    boss = get_boss()
    tabs = [tab for item in data if (tab := boss.tab_for_id(item.tab_id)) is not None]
    label, parts, gap = summary_parts(tabs, screen.columns - SETTINGS_WIDTH)
    cursor = screen.cursor

    def draw(x, y, color, text):
        cursor.x, cursor.y, cursor.fg = x, y, as_rgb(color)
        screen.draw(text)

    cursor.reset_display_attrs()
    draw(0, screen.lines - 2, 0x444B57, "─" * screen.columns)
    draw(0, screen.lines - 1, 0x9299A5, f"{SETTINGS_ICON} ")
    bar.settings_button = True
    draw(SETTINGS_WIDTH, screen.lines - 1, 0xE6E6E6, label)
    x = screen.columns - sum(gap + 2 + len(count) for *_, count in parts)
    now = monotonic()
    for symbol, color, count in parts:
        x += gap
        draw(x, screen.lines - 1, int(color[1:], 16), f"{frame(symbol, now)} {count}")
        x += 2 + len(count)
    cursor.reset_display_attrs()


def install_summary():
    """Kitty has no sidebar footer or tab sorting: add them after it draws the tabs."""
    from kitty.tab_bar import TabBar
    from kitty.utils import log_error

    # A config reload runs this file again; replace the previous wrapper.
    original = getattr(TabBar.update_vertical, "without_summary", TabBar.update_vertical)

    @wraps(original)
    def update_vertical(self, data):
        result = original(self, data)
        try:
            draw_summary(self, data)
            # Drawing updated each tab's status. Moving tabs has to wait for the draw to
            # end; the delay also skips brief statuses and lets a double click finish.
            manager = get_boss().os_window_map.get(self.os_window_id)
            if manager is not None and sorted_tabs(manager) != manager.tabs:
                def sort(_timer_id):
                    # Unless a config reload has replaced this copy, whose icons are now old.
                    if TabBar.update_vertical is update_vertical:
                        sort_tabs(manager)

                add_timer(sort, 0.5, False)
        except Exception as error:
            log_error(f"Failed to draw the tab summary or sort the tabs: {error}")
        return result

    update_vertical.without_summary = original
    TabBar.update_vertical = update_vertical

    # Kitty loads this file in the middle of a draw, which the wrapper misses.
    def redraw(_timer_id):
        for manager in get_boss().all_tab_managers:
            manager.mark_tab_bar_dirty()

    add_timer(redraw, 0, False)


def on_settings_button(bar, x, y):
    """Whether these pixel coordinates are on the settings button, if it is showing."""
    # A reload can move the bar to the top, which has no button.
    if not (bar.is_vertical and getattr(bar, "settings_button", False) and bar.contains(x, y)):
        return False
    geometry = bar.window_geometry
    return ((x - geometry.left) // bar.cell_width < SETTINGS_WIDTH
            and (y - geometry.top) // bar.cell_height == bar.screen.lines - 1)


VALID = {"sort_tabs": valid_sort, "pinned_tabs": valid_pinned,
         "questions_on_top": lambda value: isinstance(value, bool)}


def settings_path():
    from kitty.constants import config_dir

    return Path(config_dir) / "settings.json"


def load_settings():
    from kitty.utils import log_error

    try:
        saved = json.loads(settings_path().read_text())
        for key, valid in VALID.items():
            if key not in saved:
                continue  # Never chosen, or saved before this setting existed.
            if valid(saved[key]):
                SETTINGS[key] = saved[key]
            else:
                log_error(f"Ignoring the saved {key}: {saved[key]!r}")
    except FileNotFoundError:
        pass  # Nothing chosen yet.
    except Exception as error:
        log_error(f"Ignoring the saved settings: {error!r}")


def on_setting(boss, _window, data):
    """Apply and save a choice, which the settings window sends as a user variable."""
    from kitty.config import atomic_save

    key, value = data["key"], data["value"]
    if key == "pinned_tabs":
        value = (value or "").split(",")
    elif key == "questions_on_top":
        value = {"on": True, "off": False}.get(value)
    if key not in VALID or not VALID[key](value):
        return
    SETTINGS[key] = value
    RANKS.clear()
    for manager in boss.all_tab_managers:
        sort_tabs(manager)
    atomic_save(json.dumps(SETTINGS).encode(), str(settings_path()))


def close_settings():
    """Close the settings window, whichever pane it is over."""
    boss = get_boss()
    for window in boss.all_windows:
        # Not a user variable: programs can set those, and this closes the window.
        if getattr(window, "is_kitty_settings", False):
            boss.mark_window_for_close(window)


def toggle_settings(manager):
    """Open the settings over the active pane, or close them if they are already there."""
    window = manager.active_window
    # Also close it over any other pane, where it would keep showing an old choice.
    close_settings()
    if window is None or getattr(window, "is_kitty_settings", False):
        return
    overlay = get_boss().run_kitten_with_metadata(
        "scripts/kitty-settings.py",
        [SETTINGS["sort_tabs"], ",".join(SETTINGS["pinned_tabs"]), "on" if SETTINGS["questions_on_top"] else "off"],
        window=window)
    if overlay is not None:
        overlay.is_kitty_settings = True
        # Watch this window only, so that no other program can change the settings.
        overlay.watchers.on_set_user_var.append(on_setting)


def install_settings_button():
    """Kitty has no custom tab bar buttons: catch presses on ours before it handles them."""
    from kitty.fast_data_types import GLFW_MOUSE_BUTTON_LEFT, GLFW_PRESS
    from kitty.tabs import TabManager
    from kitty.utils import log_error

    # As in install_summary(), replace the previous wrapper on a config reload.
    current = TabManager.handle_tab_bar_mouse
    original = getattr(current, "without_settings", current)

    @wraps(original)
    def handle_tab_bar_mouse(self, x, y, button, modifiers, action):
        # Kitty needs a press for a click, so it ignores the release that follows.
        if (button == GLFW_MOUSE_BUTTON_LEFT and action == GLFW_PRESS
                and on_settings_button(self.tab_bar, x, y)):
            try:
                toggle_settings(self)
            except Exception as error:
                log_error(f"Failed to toggle the settings: {error}")
            return None
        return original(self, x, y, button, modifiers, action)

    handle_tab_bar_mouse.without_settings = original
    TabManager.handle_tab_bar_mouse = handle_tab_bar_mouse


def on_set_user_var(boss, window, data):
    """Global watcher: Kitty does not redraw the tab bar when a user variable changes."""
    if data.get("key") in ("pinote_pr", "pinote_task", "pinote_alerts"):
        tab = window.tabref()
        if tab is not None:
            tab.mark_tab_bar_dirty()


# Kitty also loads this file as a watcher, whose copy never sees the tabs' icons.
if __name__ == "<run_path>":
    load_settings()
    # After a config reload, an open one would still use the previous copy of this file.
    close_settings()
    install_summary()
    install_settings_button()

from base64 import b64decode
import importlib.util
from itertools import count
from pathlib import Path
import re
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unicodedata import east_asian_width
import unittest
from unittest.mock import Mock, patch


class Tab(list):
    __hash__ = object.__hash__
    active_window, name = None, ""


class IndicatorTest(unittest.TestCase):
    def test_working_unread_focus_and_active_expiry(self):
        window = SimpleNamespace(progress=SimpleNamespace(state=None), title="shell", user_vars={})
        tab = Tab([window])
        manager = SimpleNamespace(active_tab=None)
        tab.tab_manager_ref = lambda: manager
        dirty = []
        tab.mark_tab_bar_dirty = lambda: dirty.append(True)
        boss = SimpleNamespace(tab_for_id=lambda _: tab)
        timers = []
        native = ModuleType("kitty.fast_data_types")
        native.get_boss = lambda: boss
        options = SimpleNamespace(tab_title_max_lines=1)
        native.wcswidth = lambda text: sum(1 + (east_asian_width(c) == "W") for c in text)
        native.get_options = lambda: options
        native.add_timer = lambda *args: timers.append(args)
        native.remove_timer = lambda _: None
        progress = ModuleType("kitty.progress")
        progress.ProgressState = SimpleNamespace(indeterminate=object(), paused=object())
        with patch.dict(sys.modules, {"kitty": ModuleType("kitty"),
                                     "kitty.fast_data_types": native,
                                     "kitty.progress": progress}):
            spec = importlib.util.spec_from_file_location(
                "indicator", Path(__file__).resolve().parents[1] / "kitty_tab_spinner.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        fg = SimpleNamespace(_704400="", _e5c07b="", _234d20="", _98c379="", _e06c75="", _c678dd="", _5c6370="", _7d8592="", _61afef="", tab="")
        data = {"tab_id": 1, "title": "", "max_title_length": 24, "fmt": SimpleNamespace(fg=fg, italic="<i>", noitalic="</i>")}
        with patch.object(module, "monotonic", return_value=10) as clock:
            self.assertEqual(module.draw_status(data, tab), "  ")
            window.progress.state = progress.ProgressState.indeterminate
            # Eight frames a second, each followed by one space: the pie fills
            # (slices 1-8), empties (mirrored slices 7-1), then starts over.
            frames = [*range(0xF0A9E, 0xF0AA6), *range(0x100006, 0xFFFFF, -1), 0xF0A9E]
            for step, frame in enumerate(frames):
                clock.return_value = 15 + step / 8
                self.assertEqual(module.draw_status(data, tab), chr(frame) + " ")
            # Only a job is running: the clock's hand steps every half second, and the
            # working time stops. A working pane outranks it.
            window.progress.state = progress.ProgressState.paused
            for step, hour in enumerate([*range(12), 0]):
                for clock.return_value in (24 + step / 2, 24.4 + step / 2):
                    self.assertEqual(module.draw_status(data, tab), chr(0xF144B + hour) + " ")
            self.assertIsNone(module.WORKED[tab][1])
            self.assertEqual(module.STOPPED[tab], 24)  # The job does not count.
            tab.append(SimpleNamespace(progress=SimpleNamespace(state=progress.ProgressState.indeterminate),
                                       title="", user_vars={}))
            self.assertIn(module.draw_status(data, tab)[0], module.FRAMES)
            self.assertNotIn(tab, module.STOPPED)
            tab.pop()
            module.draw_status(data, tab)
            window.progress.state = None
            self.assertEqual(module.draw_status(data, tab), "\U000f0e1e ")
            clock.return_value = 100
            self.assertEqual(module.draw_status(data, tab), "\U000f0e1e ")
            manager.active_tab = tab
            self.assertEqual(module.draw_status(data, tab), "  ")
            window.progress.state = progress.ProgressState.indeterminate
            module.draw_status(data, tab)
            window.progress.state = None
            self.assertEqual(module.draw_status(data, tab), "\U000f0e1e ")
            clock.return_value = 103
            timers[-1][0](1)
            self.assertEqual(dirty, [True])
            self.assertEqual(module.draw_status(data, tab), "  ")
            # A new run must not be cleared by a previous completion timer.
            window.progress.state = progress.ProgressState.indeterminate
            self.assertIn(module.draw_status(data, tab)[0], module.FRAMES)
            timers[-1][0](1)
            self.assertIn(module.draw_status(data, tab)[0], module.FRAMES)
            # Codex's native title drives the same indicator without progress OSCs.
            window.progress.state = None
            manager.active_tab = None
            for frame in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏":
                window.title = f"codex {frame} Working | project"
                self.assertIn(module.draw_status(data, tab)[0], module.FRAMES)
            window.title = "codex | Ready | project"
            self.assertEqual(module.draw_status(data, tab), "\U000f0e1e ")
            manager.active_tab = tab
            self.assertEqual(module.draw_status(data, tab), "  ")
            window.title = "other app ⠋ Working | project"
            self.assertEqual(module.draw_status(data, tab), "  ")
            # Pinote PR status fills the idle slot; work wins, and PR status outranks unread completion.
            window.title = "shell"
            other = SimpleNamespace(progress=SimpleNamespace(state=None), title="shell",
                                    user_vars={"pinote_pr": "passing"})
            tab.append(other)
            fg._e06c75, fg._c678dd = "<red>", "<purple>"
            self.assertEqual(module.draw_status(data, tab), "\U000f02a2 ")
            window.user_vars["pinote_pr"] = "failing"
            self.assertEqual(module.draw_status(data, tab), "<red>\U000f02a2 ")
            window.user_vars["pinote_pr"] = "bogus"
            other.user_vars["pinote_pr"] = "merged"
            self.assertEqual(module.draw_status(data, tab), "<purple>\U000f02a2 ")
            window.progress.state = progress.ProgressState.indeterminate
            self.assertIn(module.draw_status(data, tab)[0], module.FRAMES)
            window.progress.state = None
            manager.active_tab = None
            self.assertEqual(module.draw_status(data, tab), "<purple>\U000f02a2 ")
            # The hidden unread check reappears once the PR status is gone, until the tab is visited.
            saved = dict(other.user_vars)
            other.user_vars.clear()
            self.assertEqual(module.draw_status(data, tab), "\U000f0e1e ")
            other.user_vars.update(saved)
            manager.active_tab = tab
            self.assertEqual(module.draw_status(data, tab), "<purple>\U000f02a2 ")
            other.user_vars.clear()
            self.assertEqual(module.draw_status(data, tab), "  ")
            other.user_vars.update(saved)
            # As a global watcher, only Pinote's changes redraw the tab bar.
            dirty.clear()
            window.tabref = lambda: tab
            module.on_set_user_var(boss, window, {"key": "other", "value": "7"})
            self.assertEqual(dirty, [])
            module.on_set_user_var(boss, window, {"key": "pinote_task", "value": "7"})
            module.on_set_user_var(boss, window, {"key": "pinote_pr", "value": None})
            self.assertEqual(dirty, [True, True])
            # All states share one icon; colour and priority tell them apart.
            fg._e5c07b, fg._98c379 = "<amber>", "<green>"
            window.user_vars["pinote_pr"] = "passing"
            other.user_vars["pinote_pr"] = "pending"
            self.assertEqual(module.draw_status(data, tab), "<amber>\U000f02a2 ")
            other.user_vars.clear()
            self.assertEqual(module.draw_status(data, tab), "<green>\U000f02a2 ")
            # Grey without a current status or when closed; any coloured state outranks it.
            fg._5c6370 = "<grey>"
            fg._c678dd = "<purple>"
            window.user_vars["pinote_pr"] = "merged"
            for state in ("unknown", "closed"):
                other.user_vars["pinote_pr"] = state
                self.assertEqual(module.draw_status(data, tab), "<purple>\U000f02a2 ")
                del window.user_vars["pinote_pr"]
                self.assertEqual(module.draw_status(data, tab), "<grey>\U000f02a2 ")
                window.user_vars["pinote_pr"] = "merged"
            # The summary counts tabs by icon; idle tabs count only towards the total.
            tabs = [Tab() for _ in range(5)]
            working, _, done = module.SUMMARY[:3]
            merged = (module.PR_ICON, "_c678dd")
            module.ICONS.update(zip(tabs, (merged, working, done, working)))
            parts = [(*working, "2"), (*done, "1"), (*merged, "1")]
            self.assertEqual(module.summary_parts(tabs, 30), ("5 tabs", parts, 2))
            self.assertEqual(module.summary_parts(tabs, 20), ("5", parts, 1))
            self.assertEqual(module.summary_parts(tabs, 9), ("5", parts[:2], 1))
            self.assertEqual(module.summary_parts(tabs[4:], 30), ("1 tab", [], 2))
            # It is drawn only when the tabs leave the last rows free.
            module.get_boss = lambda: SimpleNamespace(tab_for_id=tabs.__getitem__)
            drawn = []
            cursor = SimpleNamespace(reset_display_attrs=lambda: None)
            screen = SimpleNamespace(lines=20, columns=30, cursor=cursor,
                                     draw=lambda text: drawn.append((cursor.x, cursor.y, text)))
            items = [SimpleNamespace(tab_id=i) for i in range(5)]
            tab_bar = ModuleType("kitty.tab_bar")
            tab_bar.as_rgb = lambda color: color
            with patch.dict(sys.modules, {"kitty": ModuleType("kitty"), "kitty.tab_bar": tab_bar}):
                def draw(end, shown=5):
                    drawn.clear()
                    extents = [SimpleNamespace(y=SimpleNamespace(end=end))] * shown
                    module.draw_summary(SimpleNamespace(screen=screen, tab_extents=extents), items)
                    return list(drawn)
                pie = module.frame(module.FRAMES, clock.return_value)
                self.assertEqual(draw(16), [
                    (0, 18, "─" * 30), (0, 19, "\ueb51 "), (3, 19, "5 tabs"), (17, 19, f"{pie} 2"),
                    (22, 19, "\U000f0e1e 1"), (27, 19, "\U000f02a2 1")])
                self.assertEqual(draw(17), [])
                self.assertEqual(draw(10, shown=4), [])
            module.get_boss = lambda: boss
            # The tag and the turn's working time share the icon's line.
            other.user_vars.clear()
            window.user_vars.clear()
            fg._e5c07b, fg._7d8592, fg._98c379 = "<amber>", "<dim>", ""
            module.STATES.clear()
            module.WORKED.clear()
            # The sidebar puts the tag first, and the time and icon at the right edge.
            options.tab_title_max_lines = 3
            data["title"] = "plain"
            self.assertEqual(module.draw_title(data), "plain")
            data["title"] = "[kitty] fix tabs"
            self.assertEqual(module.draw_title(data), "[kitty]                 \nfix tabs")
            clock.return_value = 1000
            window.progress.state = progress.ProgressState.indeterminate
            other.progress.state = progress.ProgressState.indeterminate
            module.draw_title(data)
            clock.return_value = 1000.9
            self.assertRegex(module.draw_title(data), r"^\[kitty\] {15}<amber>[^ ] \nfix tabs$")
            clock.return_value = 1001
            self.assertRegex(module.draw_title(data), r"^\[kitty\] {10}<amber><i>0:01</i> <amber>[^ ] \nfix tabs$")
            clock.return_value = 1000 + 12 * 60 + 5
            self.assertRegex(module.draw_title(data), r"^\[kitty\] {9}<amber><i>12:05</i> <amber>[^ ] \nfix tabs$")
            window.progress.state = other.progress.state = None
            module.draw_title(data)
            # Idle time does not count. A short pause continues the turn.
            clock.return_value += 4
            self.assertEqual(module.draw_title(data), "[kitty]         <dim><i>12:05</i>   \nfix tabs")
            window.progress.state = progress.ProgressState.indeterminate
            module.draw_title(data)
            clock.return_value += 5
            window.progress.state = None
            self.assertIn("<i>12:10</i>", module.draw_title(data))
            # After a longer one, the next turn starts from zero.
            clock.return_value = 5000
            self.assertIn("<i>12:10</i>", module.draw_title(data))
            window.progress.state = progress.ProgressState.indeterminate
            self.assertNotIn("<i>", module.draw_title(data))
            clock.return_value = 5000 + 65 * 60 + 5
            window.progress.state = None
            module.draw_title(data)
            clock.return_value = 9000
            self.assertEqual(module.draw_title(data), "[kitty]       <dim><i>1:05:05</i>   \nfix tabs")
            data["title"] = "plain"
            self.assertEqual(module.draw_title(data), "              <dim><i>1:05:05</i>   \nplain")
            data["title"] = "[peekaboo-party] fix"
            self.assertEqual(module.draw_title(data), "[peekaboo-pa… <dim><i>1:05:05</i>   \nfix")
            data["title"] = "[项目项目项目项目] fix"
            self.assertEqual(module.draw_title(data), "[项目项目项…  <dim><i>1:05:05</i>   \nfix")
            # The top tab bar has a single line.
            options.tab_title_max_lines = 1
            data["title"] = "[kitty] fix tabs"
            self.assertEqual(module.draw_title(data), "   [kitty] <dim><i>1:05:05</i> fix tabs ")
            # A Pinote task ID joins the icon, the focused pane's first.
            other.user_vars["pinote_task"] = "42"
            window.user_vars["pinote_task"] = "1" * 19
            self.assertEqual(module.draw_title(data), "   <dim>#42 [kitty] <dim><i>1:05:05</i> fix tabs ")
            window.user_vars["pinote_task"] = "7"
            tab.active_window = other
            options.tab_title_max_lines = 3
            self.assertEqual(module.draw_title(data), "[kitty]   <dim><i>1:05:05</i> <dim>#42   \nfix tabs")
            data["title"] = "[peekaboo-party] fix"
            self.assertEqual(module.draw_title(data), "[peekabo… <dim><i>1:05:05</i> <dim>#42   \nfix")
            data["title"] = "plain"
            self.assertEqual(module.draw_title(data), "          <dim><i>1:05:05</i> <dim>#42   \nplain")
            # It takes the icon's colour, but stays readable next to the darkest grey.
            fg._e06c75, fg._5c6370 = "<red>", "<dark>"
            other.user_vars["pinote_pr"] = "failing"
            self.assertIn("<red>#42 <red>", module.draw_title(data))
            other.user_vars["pinote_pr"] = "unknown"
            self.assertIn("<dim>#42 <dark>", module.draw_title(data))

    def test_one_timer_animates_every_tab(self):
        states = SimpleNamespace(indeterminate=object(), paused=object())
        now, ids, timers, redraws, frames = 0.01, count(1), {}, [], []

        class AnimatedTab(Tab):
            tab_manager_ref = staticmethod(lambda: None)

            def mark_tab_bar_dirty(self):
                redraws.append(now)

        def add_timer(callback, delay, repeats):
            self.assertFalse(repeats)
            timers[timer := next(ids)] = callback, now + delay
            return timer

        native = ModuleType("kitty.fast_data_types")
        native.get_boss = native.get_options = native.wcswidth = None
        native.add_timer, native.remove_timer = add_timer, timers.pop
        progress = ModuleType("kitty.progress")
        progress.ProgressState = states
        path = str(Path(__file__).resolve().parents[1] / "kitty_tab_spinner.py")

        def load():
            loaded = runpy.run_path(path, run_name="animation")
            loaded["draw_status"].__globals__["monotonic"] = lambda: now
            return loaded

        with patch.dict(sys.modules, {"kitty": ModuleType("kitty"),
                                      "kitty.fast_data_types": native, "kitty.progress": progress}):
            loaded, reloaded = load(), load()
        data = {"tab_id": 1, "fmt": SimpleNamespace(
            fg=SimpleNamespace(_e5c07b="", _61afef="", _98c379="", tab=""))}
        tabs = [AnimatedTab([SimpleNamespace(progress=SimpleNamespace(state=states.indeterminate),
                                             title="shell", user_vars={})]) for _ in range(6)]

        def draw():
            frames.append([loaded["draw_status"](data, tab) for tab in tabs])
            self.assertLessEqual(len(timers), 1)

        def run(seconds):
            """Fire the timers due, drawing once after each as Kitty does; return the frames."""
            nonlocal now
            start, end = len(frames), now + seconds
            while timers and min(due for _, due in timers.values()) <= end:
                timer = min(timers, key=lambda timer: timers[timer][1])
                callback, now = timers.pop(timer)
                redraws.clear()
                callback(timer)
                if redraws:
                    draw()
            now = end
            return frames[start:]

        # Six working tabs share eight redraws a second, each with the next frame.
        draw()
        shown = run(2)
        self.assertEqual([icons[0][0] for icons in shown], [*loaded["FRAMES"], *loaded["FRAMES"]][1:17])
        # Clocks alone need two; a tab that starts working does not wait for the clock's hand.
        for tab in tabs:
            tab[0].progress.state = states.paused
        draw()
        run(0.5)  # Including the last pie frame, already due.
        self.assertEqual(len(run(2)), 4)
        tabs[0][0].progress.state = states.indeterminate
        draw()
        self.assertEqual(len(run(1)), 8)
        # Codex redraws the tab bar itself, and other icons do not move.
        for tab in tabs:
            tab[0].progress.state = None
        tabs[0][0].title = "codex ⠋ Working | project"
        draw()
        self.assertLessEqual(len(run(1)), 1)
        self.assertIn(frames[-1][0][0], loaded["FRAMES"])
        self.assertEqual(timers, {})
        # After a config reload, only the new copy's timer goes on.
        tabs[0][0].progress.state = states.indeterminate
        draw()
        loaded = reloaded
        self.assertLessEqual(len(run(1)), 9)
        self.assertEqual(len(run(1)), 8)
        self.assertEqual(len(timers), 1)

    def test_summary_follows_tab_status_across_reloads(self):
        busy = object()
        window = SimpleNamespace(progress=SimpleNamespace(state=busy), title="shell", user_vars={})
        tab = Tab([window])
        manager = SimpleNamespace(active_tab=None, dirty=0)
        manager.mark_tab_bar_dirty = lambda: setattr(manager, "dirty", manager.dirty + 1)
        tab.tab_manager_ref = lambda: manager
        boss = SimpleNamespace(tab_for_id=lambda _: tab, all_tab_managers=[manager], os_window_map={},
                               all_windows=[])
        timers, drawn, loaded = [], [], {}
        native = ModuleType("kitty.fast_data_types")
        native.get_boss = lambda: boss
        native.get_options = lambda: SimpleNamespace(tab_title_max_lines=3)
        native.wcswidth = len
        native.add_timer = lambda callback, *_: timers.append(callback)
        native.remove_timer = lambda _: None
        progress = ModuleType("kitty.progress")
        progress.ProgressState = SimpleNamespace(indeterminate=busy, paused=object())
        utils = ModuleType("kitty.utils")
        utils.log_error = self.fail
        constants = ModuleType("kitty.constants")
        constants.config_dir = "/nonexistent"
        colors = dict.fromkeys(("_e5c07b", "_98c379", "_7d8592", "tab"), "")
        title = {"tab_id": 1, "title": "[kitty] fix", "max_title_length": 29,
                 "fmt": SimpleNamespace(fg=SimpleNamespace(**colors), italic="", noitalic="")}

        class TabBar:
            screen = SimpleNamespace(lines=20, columns=30, draw=drawn.append,
                                     cursor=SimpleNamespace(reset_display_attrs=lambda: None))
            tab_extents = [SimpleNamespace(y=SimpleNamespace(end=1))]
            os_window_id = 1
            window_geometry = SimpleNamespace(left=5, top=10)
            cell_width, cell_height, is_vertical = 10, 20, True

            def contains(self, x, y):
                return 5 <= x < 305 and 10 <= y < 410

            def update_vertical(self, data):
                drawn.clear()
                loaded["draw_title"](title)
                return "result"

        tab_bar = ModuleType("kitty.tab_bar")
        tab_bar.TabBar, tab_bar.as_rgb = TabBar, lambda color: color
        native.GLFW_MOUSE_BUTTON_LEFT, native.GLFW_PRESS, clicks = 0, 1, []

        class TabManager:
            tab_bar = TabBar()
            active_window = pane = SimpleNamespace()

            def handle_tab_bar_mouse(self, *event):
                clicks.append(event)

        tabs = ModuleType("kitty.tabs")
        tabs.TabManager = TabManager
        overlay = SimpleNamespace(watchers=SimpleNamespace(on_set_user_var=[]))
        opened, closed = [], []
        boss.run_kitten_with_metadata = lambda *args, window: opened.append((*args, window)) or overlay
        boss.mark_window_for_close = closed.append
        original = TabBar.update_vertical
        path = str(Path(__file__).resolve().parents[1] / "kitty_tab_spinner.py")
        with patch.dict(sys.modules, {"kitty": ModuleType("kitty"), "kitty.fast_data_types": native,
                                      "kitty.progress": progress, "kitty.utils": utils,
                                      "kitty.constants": constants,
                                      "kitty.tab_bar": tab_bar, "kitty.tabs": tabs}):
            runpy.run_path(path, run_name="__kitty_watcher__")
            self.assertIs(TabBar.update_vertical, original)

            def counts():
                self.assertEqual(TabBar().update_vertical([SimpleNamespace(tab_id=1)]), "result")
                self.assertEqual(drawn[:3], ["─" * 30, "\ueb51 ", "1 tab"])
                return drawn[3:]

            for load in (1, 2):  # The second one is a config reload.
                loaded = runpy.run_path(path)
                self.assertIs(TabBar.update_vertical.without_summary, original)
                timers.pop()(1)
                self.assertEqual(manager.dirty, load)
                window.progress.state, manager.active_tab = busy, None
                self.assertRegex(counts()[0], f"^[{loaded['FRAMES']}] 1$")
                window.progress.state = None
                self.assertEqual(counts(), ["\U000f0e1e 1"])
                manager.active_tab = tab
                self.assertEqual(counts(), [])

            clicked = TabManager()
            clicked.handle_tab_bar_mouse(6, 400, 0, 0, 1)  # Hidden: not drawn yet.
            clicked.tab_bar.update_vertical([SimpleNamespace(tab_id=1)])
            clicked.handle_tab_bar_mouse(36, 400, 0, 0, 1)  # Right of the gear.
            clicked.handle_tab_bar_mouse(6, 380, 0, 0, 1)  # Above it.
            self.assertEqual((len(clicks), opened), (3, []))
            clicked.handle_tab_bar_mouse(34, 400, 0, 0, 1)
            self.assertEqual(opened, [("scripts/kitty-settings.py", ["manual", "alerts,ai", "off"], clicked.pane)])
            self.assertEqual(overlay.watchers.on_set_user_var, [loaded["on_setting"]])
            boss.all_windows.append(overlay)
            clicked.active_window = overlay
            clicked.handle_tab_bar_mouse(6, 400, 0, 0, 1)
            self.assertEqual((len(clicks), len(opened), closed), (3, 1, [overlay]))
            # Over another pane, the gear replaces the one still open; a reload closes it.
            clicked.active_window = clicked.pane
            clicked.handle_tab_bar_mouse(6, 400, 0, 0, 1)
            self.assertEqual((len(opened), closed), (2, [overlay] * 2))
            runpy.run_path(path)
            self.assertEqual(closed, [overlay] * 3)

    def test_tabs_stay_in_the_chosen_order(self):
        class Tab:
            active_window, task, alerts = None, None, None

            def __init__(self, id, title):
                self.id, self.name, self.effective_title = id, title, title

            def __iter__(self):
                return iter([SimpleNamespace(user_vars={"pinote_task": self.task, "pinote_alerts": self.alerts})])

            def tab_manager_ref(self):
                return manager

        class Manager:
            tabs = [Tab(9, "[AI]"), Tab(4, "[pi-review] beta"), Tab(3, "[AI]"),
                    Tab(2, "[Kitty] gamma"), Tab(1, "[pi] alpha")]
            active_index = 1

            @property
            def active_tab(self):
                return self.tabs[self.active_index]

            def apply_tab_ordering(self, ids):
                self.tabs.sort(key=lambda tab: ids.index(tab.id))

            def _set_active_tab(self, index, store_in_history):
                self.active_index = index

            def mark_tab_bar_dirty(self):
                pass

            def handle_tab_bar_mouse(self, *event):
                pass

        class TabBar:
            os_window_id, screen, tab_extents = 1, None, ()

            def update_vertical(self, data):
                pass

        class Handler:
            atomic_update = staticmethod(lambda function: function)
            cmd = Mock()
            screen_size = SimpleNamespace(rows=7)  # Too short for all the choices.

            def write(self, text):
                written.append(text)

        manager, timers, errors, written = Manager(), [], [], []
        boss = SimpleNamespace(all_tab_managers=[manager], os_window_map={1: manager}, all_windows=[])
        modules = {name: ModuleType(name) for name in (
            "kitty", "kitty.config", "kitty.constants", "kitty.fast_data_types", "kitty.progress",
            "kitty.tab_bar", "kitty.tabs", "kitty.utils", "kittens", "kittens.tui",
            "kittens.tui.handler", "kittens.tui.loop", "kittens.tui.operations")}
        native = modules["kitty.fast_data_types"]
        native.get_boss, native.get_options, native.wcswidth = lambda: boss, None, len
        native.GLFW_MOUSE_BUTTON_LEFT, native.GLFW_PRESS = 0, 1
        native.add_timer = lambda callback, *_: timers.append(callback)
        native.remove_timer = lambda _: None
        native.Color = Mock()
        modules["kittens.tui.handler"].Handler = Handler
        loop = modules["kittens.tui.loop"].Loop = Mock()
        modules["kittens.tui.loop"].MouseButton = SimpleNamespace(LEFT=1)
        modules["kittens.tui.operations"].MouseTracking = Mock()
        modules["kittens.tui.operations"].styled = lambda text, bg=None, **_: f">{text}" if bg else text
        modules["kitty.progress"].ProgressState = None
        modules["kitty.tab_bar"].TabBar, modules["kitty.tab_bar"].as_rgb = TabBar, None
        modules["kitty.tabs"].TabManager = Manager
        modules["kitty.utils"].log_error = errors.append
        modules["kitty.config"].atomic_save = lambda data, path: Path(path).write_bytes(data)
        path = str(Path(__file__).resolve().parents[1] / "kitty_tab_spinner.py")
        with TemporaryDirectory() as directory, patch.dict(sys.modules, modules):
            modules["kitty.constants"].config_dir = directory
            loaded = runpy.run_path(path)
            kitten = runpy.run_path(str(Path(path).parent / "scripts/kitty-settings.py"))
            # Kitty's runner supplies just the script name for a direct launch.
            with patch("sys.stdin", Mock(isatty=lambda: True)), patch("builtins.print") as output, \
                    patch("builtins.input") as prompt:
                kitten["main"](["scripts/kitty-settings.py"])
                output.assert_called_once_with("Open Kitty settings from the gear in the tab sidebar.")
                prompt.assert_called_once_with("Press Enter to close.")
            loop.assert_not_called()

            def order():
                self.assertEqual(manager.active_tab.id, active)
                return [tab.id for tab in manager.tabs]

            def choose(label, group="Primary"):
                """Go down to a choice, then click it where the settings window shows it."""
                window = kitten["Settings"](loaded["SETTINGS"]["sort_tabs"], ",".join(loaded["SETTINGS"]["pinned_tabs"]), "off")
                window.draw()
                for _ in range(20):
                    rows = written[-1].split("\r\n")
                    y = next(i for i, row in enumerate(rows) if row.startswith(">"))
                    if label in rows[y] and f"{group} sort" in rows[:y]:
                        break
                    window.on_key(SimpleNamespace(matches="down".__eq__))
                else:
                    self.fail(f"Could not select {group} sort: {label}")
                written.clear()
                window.on_click(SimpleNamespace(cell_y=y, buttons=1))
                key, value = re.fullmatch("\x1b]1337;SetUserVar=(.+?)=(.+)\a", written[0]).groups()
                loaded["on_setting"](boss, None, {"key": key, "value": b64decode(value).decode()})
                self.assertIn(f"● {label}", written[1])
                return order()

            def draw():
                timers.clear()
                TabBar().update_vertical([])
                for timer in timers:
                    timer(1)
                return order()

            active = 4
            self.assertEqual(draw(), [9, 4, 3, 2, 1])  # Manual until you choose.
            loaded["on_setting"](boss, None, {"key": "sort_tabs", "value": "bogus"})
            self.assertEqual(order(), [9, 4, 3, 2, 1])
            # Only the first [AI] tab is pinned.
            self.assertEqual(choose("Tag"), [9, 3, 2, 1, 4])
            self.assertEqual(choose("Title"), [9, 3, 1, 4, 2])
            self.assertEqual(choose("Opened"), [9, 1, 2, 3, 4])
            self.assertEqual(choose("Manual"), [9, 1, 2, 3, 4])

            working, waiting, done, failing = loaded["SUMMARY"][:4]
            tabs = {tab.id: tab for tab in manager.tabs}
            icons = loaded["ICONS"]
            icons.update({tabs[1]: working, tabs[2]: waiting, tabs[3]: failing, tabs[4]: done})
            self.assertEqual(choose("Status"), [9, 4, 3, 2, 1])
            # Visiting the finished tab clears its check, but only leaving it moves it.
            del icons[tabs[4]]
            self.assertEqual(draw(), [9, 4, 3, 2, 1])
            manager.active_index, active = 2, 3
            self.assertEqual(draw(), [9, 3, 2, 1, 4])

            # Within a status, the longest wait first. A new run in the active tab moves it later.
            icons.update({tabs[1]: done, tabs[2]: done, tabs[3]: done})
            stopped = loaded["STOPPED"]
            stopped.update({tabs[1]: 20, tabs[2]: 30, tabs[3]: 10})
            manager.active_index, active = 4, 4
            self.assertEqual(choose("Waiting", "Secondary"), [9, 3, 1, 2, 4])
            manager.active_index, active = 1, 3
            del stopped[tabs[3]]
            self.assertEqual(draw(), [9, 3, 1, 2, 4])
            manager.active_index, active = 4, 4
            self.assertEqual(draw(), [9, 1, 2, 3, 4])
            # By number, not as text; tabs without a task go last.
            tabs[4].task, tabs[2].task = "99", "100"
            self.assertEqual(choose("Added"), [9, 4, 2, 1, 3])
            manager.active_index, active = 4, 3
            choose("Title")
            choose("Opened")
            self.assertEqual(choose("Tag"), [9, 3, 2, 1, 4])
            manager.tabs += [Tab(6, "Shell"), Tab(5, "[Kitty] delta")]
            timers.clear()
            TabBar().update_vertical([])
            loaded = runpy.run_path(path)  # A config reload, which cancels the sort still due.
            timers[0](1)
            self.assertEqual(order(), [9, 3, 2, 1, 4, 6, 5])
            self.assertEqual(draw(), [9, 3, 2, 5, 1, 4, 6])

            # Title breaks ties within a tag, including after a reload and a rename.
            self.assertEqual(choose("Title", "Secondary"), [9, 3, 5, 2, 1, 4, 6])
            # Selecting the same key reverses only that level, even across reloads.
            self.assertEqual(choose("Title", "Secondary"), [9, 3, 2, 5, 1, 4, 6])
            self.assertEqual(choose("Tag"), [9, 6, 4, 1, 2, 5, 3])
            loaded = runpy.run_path(path)
            self.assertEqual(choose("Title", "Secondary"), [9, 6, 4, 1, 5, 2, 3])
            self.assertEqual(choose("Tag"), [9, 3, 5, 2, 1, 4, 6])
            tabs[2].effective_title = "[Kitty] beta"
            self.assertEqual(draw(), [9, 3, 2, 5, 1, 4, 6])
            choose("None", "Secondary")
            tabs[2].effective_title = "[Kitty] gamma"
            self.assertEqual(draw(), [9, 3, 2, 5, 1, 4, 6])

            # Pinote's alerts tab stays pinned next to [AI], in the order chosen in the settings.
            tabs[4].alerts = "1:2259"
            self.assertEqual(draw(), [4, 9, 3, 2, 5, 1, 6])
            window = kitten["Settings"]("tag", "alerts,ai", "off")
            window.draw()
            for name, pinned in (("ai", [9, 4]), ("ai", [9, 4]), ("alerts", [4, 9]), ("ai", [9, 4])):
                written.clear()
                window.choose(("Pinned", name))
                for value in re.findall("SetUserVar=pinned_tabs=(.+)\a", "".join(written)):
                    loaded["on_setting"](boss, None, {"key": "pinned_tabs", "value": b64decode(value).decode()})
                self.assertEqual(order(), [*pinned, 3, 2, 5, 1, 6])
            for value in ("ai", "ai,ai", None):
                loaded["on_setting"](boss, None, {"key": "pinned_tabs", "value": value})
            loaded = runpy.run_path(path)
            self.assertEqual(draw(), [9, 4, 3, 2, 5, 1, 6])
            self.assertEqual(choose("Manual"), [9, 4, 3, 2, 5, 1, 6])
            # The variable goes when Pinote's Pi quits; other values do not pin a tab.
            tabs[4].alerts, tabs[1].alerts = "x", "0"
            self.assertEqual(draw(), [9, 1, 4, 3, 2, 5, 6])
            # Only one is pinned, and [AI] keeps its place behind two or with an alert session of its own.
            tabs[4].alerts = tabs[9].alerts = "0"
            top = [tabs[1], tabs[4], tabs[9]]
            manager.tabs[:] = [*top, *(tab for tab in manager.tabs if tab not in top)]
            manager.active_index = 3
            self.assertEqual(draw(), [9, 1, 4, 3, 2, 5, 6])

            # Questions go below the pinned tabs, with any sort, until turned off again.
            tabs = {tab.id: tab for tab in manager.tabs}
            tabs[5].effective_title, tabs[2].effective_title = "[Kitty] why?", "[Kitty] how? "
            window = kitten["Settings"]("manual", "ai,alerts", "off")

            def toggle_questions():
                written.clear()
                window.choose(("Questions", "questions"))
                value = re.search("SetUserVar=questions_on_top=(.+)\a", "".join(written))[1]
                loaded["on_setting"](boss, None, {"key": "questions_on_top", "value": b64decode(value).decode()})
                return order()

            self.assertEqual(draw(), [9, 1, 4, 3, 2, 5, 6])
            self.assertEqual(toggle_questions(), [9, 1, 2, 5, 4, 3, 6])
            loaded["on_setting"](boss, None, {"key": "questions_on_top", "value": "bogus"})
            loaded = runpy.run_path(path)
            self.assertEqual(choose("Title"), [9, 1, 2, 5, 3, 4, 6])
            tabs[2].effective_title = "[Kitty] how"
            self.assertEqual(draw(), [9, 1, 5, 3, 4, 2, 6])
            self.assertEqual(toggle_questions(), [9, 1, 3, 4, 2, 6, 5])

            self.assertEqual(errors, [])
            Path(directory, "settings.json").write_text('{"sort_tabs": "tag", "pinned_tabs": ["ai"]}')
            self.assertEqual(runpy.run_path(path)["SETTINGS"], {
                "sort_tabs": "tag", "pinned_tabs": ["alerts", "ai"], "questions_on_top": False})
            Path(directory, "settings.json").write_text("[")
            self.assertEqual(runpy.run_path(path)["SETTINGS"], {
                "sort_tabs": "manual", "pinned_tabs": ["alerts", "ai"], "questions_on_top": False})
            self.assertEqual(len(errors), 2)


if __name__ == "__main__":
    unittest.main()

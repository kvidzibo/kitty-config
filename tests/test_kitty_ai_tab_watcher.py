import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Tab:
    ids = 0

    def __init__(self, name, cwd=None):
        Tab.ids += 1
        self.id, self.name, self.cwd = Tab.ids, name, cwd

    def __iter__(self):
        return iter([SimpleNamespace(user_vars={"pinote_alerts": "0"} if self.name == "alerts" else {})])

    def set_title(self, title):
        self.name = title


class Manager:
    def __init__(self, *names):
        self.tabs = [Tab(name) for name in names]
        self.active_tab = self.tabs[-1]

    def new_tab(self, special_window, location, title):
        assert location == "first"
        self.active_tab = Tab(title, special_window.cwd)
        self.tabs.insert(0, self.active_tab)
        return self.active_tab

    def swap_tabs(self, a, b):
        self.tabs[a], self.tabs[b] = self.tabs[b], self.tabs[a]

    def set_active_tab(self, tab):
        self.active_tab = tab

    @property
    def names(self):
        return [tab.name for tab in self.tabs]


class KittyAiTabWatcherTests(unittest.TestCase):
    def setUp(self):
        self.timers = []
        modules = {name: ModuleType(name) for name in ("kitty", "kitty.fast_data_types", "kitty.tabs")}
        modules["kitty.fast_data_types"].add_timer = lambda fn, *args: self.timers.append(fn)
        modules["kitty.tabs"].SpecialWindow = lambda cmd, cwd: SimpleNamespace(cwd=cwd)
        path = Path(__file__).resolve().parents[1] / "kitty/ai_tab_watcher.py"
        spec = importlib.util.spec_from_file_location("ai_tab_watcher", path)
        self.watcher = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.watcher)

    def update(self, *managers, **state):
        boss = SimpleNamespace(**{"shutting_down": False, "is_quitting": False, **state},
                               os_window_map=dict(managers))
        self.watcher.on_tab_bar_dirty(boss, None, {})
        self.watcher.on_tab_bar_dirty(boss, None, {})
        self.assertEqual(len(self.timers), 1)
        self.timers.pop()(None)

    def test_opens_reopens_renames_and_moves_back(self):
        manager = Manager("one", "two")
        active = manager.active_tab
        self.update((1, manager))
        self.assertEqual(manager.names, ["[AI]", "one", "two"])
        self.assertEqual(manager.tabs[0].cwd, str(Path.home() / "AI"))
        self.assertIs(manager.active_tab, active)

        ai = manager.tabs.pop(0)
        ai.name = "renamed"
        manager.tabs.append(ai)
        self.update((1, manager))
        self.assertEqual(manager.names, ["[AI]", "one", "two"])
        self.assertIs(manager.tabs[0], ai)
        self.assertIs(manager.active_tab, active)

        manager.tabs.pop(0)
        self.update((1, manager))
        self.assertEqual(manager.names, ["[AI]", "one", "two"])
        self.assertIsNot(manager.tabs[0], ai)

    def test_adopts_restored_tab(self):
        manager = Manager("one", "[AI]")
        self.update((1, manager))
        self.assertEqual(manager.names, ["[AI]", "one"])

    def test_only_pinotes_alerts_tab_may_precede_it(self):
        manager = Manager("alerts", "one", "[AI]")
        self.update((1, manager))
        self.assertEqual(manager.names, ["alerts", "[AI]", "one"])
        self.update((1, manager))
        self.assertEqual(manager.names, ["alerts", "[AI]", "one"])
        manager.tabs[0].name = "ended"
        self.update((1, manager))
        self.assertEqual(manager.names, ["[AI]", "ended", "one"])

    def test_leaves_other_windows_and_quitting_alone(self):
        main, other = Manager("one"), Manager("preview")
        self.update((1, main), (2, other), is_quitting=True)
        self.assertEqual(main.names, ["one"])
        self.update((1, main), (2, other))
        self.assertEqual(main.names, ["[AI]", "one"])
        self.update((2, other))
        self.assertEqual(other.names, ["preview"])


if __name__ == "__main__":
    unittest.main()

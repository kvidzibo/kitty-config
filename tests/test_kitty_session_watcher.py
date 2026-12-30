from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import sys
import unittest
from unittest.mock import patch


class KittySessionWatcherTests(unittest.TestCase):
    def test_saves_settled_layout_but_preserves_snapshot_during_quit(self):
        timers = []
        errors = []

        def add_timer(callback, delay, repeats):
            self.assertEqual((delay, repeats), (5, False))
            timers.append(callback)

        with TemporaryDirectory() as directory:
            modules = {name: ModuleType(name) for name in (
                "kitty", "kitty.boss", "kitty.child", "kitty.config", "kitty.constants", "kitty.fast_data_types", "kitty.utils"
            )}
            cached = []

            @contextmanager
            def cached_process_data():
                cached.append(True)
                yield
                cached.pop()

            def serialize(path):
                self.assertTrue(cached, "each pane would read every process again")
                return layout

            modules["kitty.child"].cached_process_data = cached_process_data
            closed = []
            modules["kitty.boss"].Boss = Boss = type("Boss", (), {
                "on_os_window_closed": lambda self, os_window_id: closed.append(os_window_id)})
            modules["kitty.config"].atomic_save = lambda data, path: Path(path).write_bytes(data)
            modules["kitty.constants"].config_dir = directory
            modules["kitty.fast_data_types"].add_timer = add_timer
            modules["kitty.utils"].log_error = errors.append
            path = Path(__file__).resolve().parents[1] / "kitty/session_watcher.py"
            spec = importlib.util.spec_from_file_location("session_watcher", path)
            watcher = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, modules), patch.dict(os.environ, XDG_STATE_HOME=directory):
                spec.loader.exec_module(watcher)

            layout = ["new_tab project", "cd /tmp", "launch bash", "launch bash"]
            boss = Boss()
            boss.shutting_down, boss.serialize_state_as_session = False, serialize
            tabs = [SimpleNamespace(id=1, name="project"), SimpleNamespace(id=2, name="")]
            manager = SimpleNamespace(tabs=tabs, active_tab=tabs[0])
            boss.all_tab_managers = [manager]
            snapshot = Path(directory) / "main.session"
            watcher.on_close(boss, None, {})
            watcher.on_tab_bar_dirty(boss, None, {})
            self.assertEqual(len(timers), 1)
            layout.pop()  # Removal completes after the close callback.
            timers.pop()(None)
            self.assertEqual(snapshot.read_text(), "new_tab project\ncd /tmp\nlaunch\n")

            # Icon frames redraw the tab bar without changing the tabs.
            watcher.on_tab_bar_dirty(boss, None, {})
            self.assertEqual(timers, [])
            changes = (lambda: tabs.reverse(), lambda: setattr(tabs[0], "name", "renamed"),
                       lambda: setattr(manager, "active_tab", tabs[0]), lambda: tabs.pop(0))
            for change in changes:
                change()
                watcher.on_tab_bar_dirty(boss, None, {})
                timers.pop()(None)

            # The window closes before the timer fires: save the whole layout first, but not
            # what is left of it while its panes close.
            watcher.on_load(boss, {})
            watcher.on_load(boss, {})
            layout[0] = "new_tab late"
            watcher.on_focus_change(boss, None, {})
            # A timed save that fails leaves the change waiting.
            with patch.object(watcher, "atomic_save", side_effect=OSError(28, "disk full", str(snapshot))):
                timers.pop()(None)
            self.assertIn("disk full", errors.pop())
            self.assertNotIn("late", snapshot.read_text())
            boss.on_os_window_closed(1)
            self.assertIn("late", snapshot.read_text())
            layout[0] = "new_tab project"
            watcher.on_close(boss, None, {"reason": "os_window"})
            boss.on_os_window_closed(2)
            self.assertIn("late", snapshot.read_text())
            self.assertEqual(closed, [1, 2])  # The wrapper is installed once.
            # The remaining layout could not be saved, so closing the last window tries again.
            with patch.object(watcher, "atomic_save", side_effect=OSError(28, "disk full", str(snapshot))):
                timers.pop()(None)
            errors.clear()
            boss.on_os_window_closed(3)
            self.assertIn("project", snapshot.read_text())

            # A closed final pane must not erase the last usable layout.
            watcher.on_close(boss, None, {})
            layout.clear()
            timers.pop()(None)
            self.assertIn("launch", snapshot.read_text())

            layout[:] = ["new_tab final", "cd /tmp", "launch --env=SECRET=value bash"]
            watcher.on_resize(boss, None, {})
            watcher.on_quit(boss, None, {"confirmed": False})
            self.assertIn("project", snapshot.read_text())
            watcher.on_quit(boss, None, {"confirmed": True})
            saved = snapshot.read_text()
            self.assertEqual(saved, "new_tab final\ncd /tmp\nlaunch\n")
            layout[:] = ["new_tab teardown", "launch bash"]
            watcher.on_close(boss, None, {})
            timers.pop()(None)
            self.assertEqual(snapshot.read_text(), saved)
            self.assertEqual(errors, [])

            log = (Path(directory) / "kitty-config/session.log").read_text()
            entries = [line.split(" ", 2)[2].rpartition(" in ")[0] for line in log.splitlines()]
            self.assertEqual(entries, [
                "close,tabs: written", *["tabs: unchanged"] * 4,
                "focus: failed: disk full", "focus,os-window-closing,retry: written",
                "os-window-closing: failed: disk full", "os-window-closing,retry: written", "close: kept, no panes left", "quit,resize: written"])

            # Saving works without the log.
            handler, = watcher._log.handlers
            handler.close()
            watcher._log.removeHandler(handler)
            Path(directory, "file").touch()
            for state in (Path(directory, "file"), "~no-such-user/state"):
                snapshot.unlink()
                with patch.dict(sys.modules, modules), patch.dict(os.environ, XDG_STATE_HOME=str(state)):
                    spec.loader.exec_module(watcher)
                self.assertIn("not logged", errors.pop())
                watcher.on_quit(boss, None, {"confirmed": True})
                self.assertIn("teardown", snapshot.read_text())
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()

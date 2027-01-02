from contextlib import contextmanager
import importlib.util
import os
import runpy
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import sys
import time
import unittest
from unittest.mock import patch


# The part of Kitty that the writer uses, in Kitty and in its own process.
CONFIG = """
from pathlib import Path

def atomic_save(data, path):
    if Path(path).with_name("full").exists():
        raise OSError(28, "disk full", path)
    Path(path).write_bytes(data)
"""
UTILS = """
from pathlib import Path

def log_error(message):
    with Path(__file__).with_name("errors").open("a") as file:
        print(message, file=file)
"""


class KittySessionWatcherTests(unittest.TestCase):
    def test_saves_settled_layout_but_preserves_snapshot_during_quit(self):
        timers = []
        polls = []
        periodic = []

        def add_timer(callback, delay, repeats):
            {(5, False): timers, (0.05, False): polls, (300, True): periodic}[delay, repeats].append(callback)

        def poll():
            time.sleep(0.01)
            polls.pop()(None)

        def save():
            timers.pop()(None)
            while polls:
                poll()

        with TemporaryDirectory() as directory:
            modules = {name: ModuleType(name) for name in (
                "kitty", "kitty.boss", "kitty.child", "kitty.config", "kitty.constants", "kitty.fast_data_types",
                "kitty.session", "kitty.utils"
            )}
            stub = Path(directory) / "stub/kitty"
            stub.mkdir(parents=True)
            for name, source in (("config", CONFIG), ("utils", UTILS)):
                (stub / f"{name}.py").write_text(source)
                vars(modules[f"kitty.{name}"]).update(runpy.run_path(str(stub / f"{name}.py")))
            executable = Path(directory) / "kitty"
            executable.write_text(f'#!/bin/sh\nshift\nPYTHONPATH={stub.parent} exec {sys.executable} "$@"\n')
            executable.chmod(0o755)
            full = Path(directory) / "full"

            def errors():
                file = stub / "errors"
                text = file.read_text() if file.exists() else ""
                file.unlink(missing_ok=True)
                return text

            cached = []
            groups = []
            cache = modules["kitty.child"].process_data_cache = SimpleNamespace()

            @contextmanager
            def cached_process_data():
                cached.append(True)
                yield
                cached.pop()

            def serialize(path, options):
                self.assertEqual(options, ["--match=not var:kitty_image_preview=1"])
                self.assertTrue(cached, "each pane would read every process again")
                groups.append(cache.cached_result)
                return layout

            modules["kitty.child"].cached_process_data = cached_process_data
            closed = []
            modules["kitty.boss"].Boss = Boss = type("Boss", (), {
                "on_os_window_closed": lambda self, os_window_id: closed.append(os_window_id)})
            modules["kitty.constants"].config_dir = directory
            modules["kitty.constants"].kitty_exe = lambda: str(executable)
            modules["kitty.fast_data_types"].add_timer = add_timer
            modules["kitty.fast_data_types"].get_options = lambda: None
            modules["kitty.session"].parse_save_as_options_spec_args = lambda args: (args, [])
            modules["kitty.session"].parse_session = lambda text, options, session_path: [
                SimpleNamespace(tabs=[line for line in text.splitlines() if line.startswith("new_tab")])]
            modules["kitty.session"].session_launch_line = shlex.join
            modules["kitty.utils"].shlex_split = lambda line, ansi: shlex.split(line)
            path = Path(__file__).resolve().parents[1] / "kitty/session_watcher.py"
            spec = importlib.util.spec_from_file_location("session_watcher", path)
            watcher = importlib.util.module_from_spec(spec)
            environment = patch.dict(os.environ, XDG_STATE_HOME=directory)
            environment.start()
            self.addCleanup(environment.stop)
            modules = patch.dict(sys.modules, modules)
            modules.start()
            self.addCleanup(modules.stop)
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
            save()
            self.assertIn(os.getpid(), groups[-1][os.getpgrp()])
            self.assertEqual(snapshot.read_text(), "new_tab project\ncd /tmp\nlaunch\n")

            # Icon frames redraw the tab bar without changing the tabs.
            watcher.on_tab_bar_dirty(boss, None, {})
            self.assertEqual(timers, [])
            changes = (lambda: tabs.reverse(), lambda: setattr(tabs[0], "name", "renamed"),
                       lambda: setattr(manager, "active_tab", tabs[0]), lambda: tabs.pop(0))
            for change in changes:
                change()
                watcher.on_tab_bar_dirty(boss, None, {})
                save()

            # A change while the save runs gets its own save.
            watcher.on_resize(boss, None, {})
            timers.pop()(None)
            while watcher._writing is None:
                poll()
            layout[0] = "new_tab changed"
            watcher.on_focus_change(boss, None, {})
            self.assertEqual(timers, [])
            while polls:
                poll()
            self.assertNotIn("changed", snapshot.read_text())
            save()
            self.assertIn("changed", snapshot.read_text())

            # So does one while a save fails.
            watcher.on_resize(boss, None, {})
            full.touch()
            layout[0] = "new_tab lost"
            timers.pop()(None)
            while watcher._writing is None:
                poll()
            layout[0] = "new_tab newer"
            watcher.on_focus_change(boss, None, {})
            while polls:
                poll()
            full.unlink()
            self.assertIn("disk full", errors())
            save()
            self.assertIn("newer", snapshot.read_text())

            # Kitty saves by itself when it cannot start a process.
            layout[0] = "new_tab alone"
            watcher.on_resize(boss, None, {})
            with patch.object(watcher.subprocess, "Popen", side_effect=OSError(11, "no processes")):
                save()
            self.assertIn("alone", snapshot.read_text())

            # The window closes before the timer fires: save the whole layout first, but not
            # what is left of it while its panes close.
            watcher.on_load(boss, {})
            watcher.on_load(boss, {})
            self.assertEqual(len(periodic), 1)
            # Saves replace a file that Kitty could not read at startup only after moving it.
            saved = snapshot.read_bytes()
            unreadable = [saved + b"\xff", saved + b"\xfe"]
            for content in unreadable:
                snapshot.write_bytes(content)
                os.utime(snapshot, (0, 0))
                watcher._check_restore()
                self.assertIn("restore failed", errors())
                watcher.on_resize(boss, None, {})
                with patch.object(Path, "rename", side_effect=OSError(13, "denied")):
                    save()
                self.assertIn("denied", errors())
                self.assertEqual(snapshot.read_bytes(), content)
                watcher.on_resize(boss, None, {})
                save()
                self.assertEqual(snapshot.read_bytes(), saved)
            kept = sorted(Path(directory).glob("main.session.invalid-*"))
            self.assertEqual([file.read_bytes() for file in kept], unreadable)
            layout[0] = "new_tab late"
            watcher.on_focus_change(boss, None, {})
            # A timed save that fails leaves the change waiting.
            full.touch()
            save()
            full.unlink()
            self.assertEqual(timers, [])
            self.assertIn("disk full", errors())
            self.assertNotIn("late", snapshot.read_text())
            boss.on_os_window_closed(1)
            self.assertIn("late", snapshot.read_text())
            layout[0] = "new_tab project"
            watcher.on_close(boss, None, {"reason": "os_window"})
            boss.on_os_window_closed(2)
            self.assertIn("late", snapshot.read_text())
            self.assertEqual(closed, [1, 2])  # The wrapper is installed once.
            # The remaining layout could not be saved, so closing the last window tries again.
            full.touch()
            save()
            full.unlink()
            errors()
            boss.on_os_window_closed(3)
            self.assertIn("project", snapshot.read_text())

            # A closed final pane must not erase the last usable layout.
            watcher.on_close(boss, None, {})
            layout.clear()
            save()
            self.assertIn("launch", snapshot.read_text())

            layout[:] = ["new_tab final", "cd /tmp", "launch --env=SECRET=value bash"]
            periodic[0](None)
            watcher.on_quit(boss, None, {"confirmed": False})
            self.assertIn("project", snapshot.read_text())
            # Kitty quits while an older snapshot is being written.
            timers.pop()(None)
            while watcher._writing is None:
                poll()
            layout[2] += " -c true"
            layout[0] = "new_tab last"
            older = watcher._writing[0]
            watcher.on_quit(boss, None, {"confirmed": True})
            saved = snapshot.read_text()
            self.assertIsNotNone(older.returncode)
            self.assertEqual(saved, "new_tab last\ncd /tmp\nlaunch\n")
            while polls:
                poll()
            layout[:] = ["new_tab teardown", "launch bash"]
            watcher.on_close(boss, None, {})
            self.assertEqual((timers, polls), ([], []))
            self.assertEqual(snapshot.read_text(), saved)
            self.assertEqual(errors(), "")

            log = (Path(directory) / "kitty-config/session.log").read_text()
            self.assertEqual(log.count("waited for the previous save"), 1)
            self.assertEqual([line.split("restore: ")[1] for line in log.splitlines() if " restore: " in line],
                             ["1 tabs", *["failed: UnicodeDecodeError"] * 2])
            for file in kept:
                self.assertIn(f"kept the unreadable layout as {file.name}\n", log)
            self.assertIn("close,tabs: written, 1 tabs in ", log)
            self.assertIn("close: kept, no panes left, 0 tabs in ", log)
            entries = [line.split(" ", 2)[2].partition(" tabs in ")[0].rpartition(", ")[0]
                       for line in log.splitlines() if " tabs in " in line]
            self.assertEqual(entries, [
                "close,tabs: written", *["tabs: unchanged"] * 4, "resize: unchanged", "focus: written",
                "resize: failed: disk full", "focus,resize,retry: written", "resize: written",
                *["resize,retry: written"] * 2,
                "focus: failed: disk full", "focus,os-window-closing,retry: written",
                "os-window-closing: failed: disk full", "os-window-closing,retry: written", "close: kept, no panes left", "periodic: written", "quit: written"])

            # Saving works without the log.
            Path(directory, "file").touch()
            for state in (Path(directory, "file"), "~no-such-user/state"):
                snapshot.unlink()
                with patch.dict(os.environ, XDG_STATE_HOME=str(state)):
                    watcher.on_quit(boss, None, {"confirmed": True})
                self.assertIn("not logged", errors())
                self.assertIn("teardown", snapshot.read_text())


if __name__ == "__main__":
    unittest.main()

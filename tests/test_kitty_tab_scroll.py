import importlib.util
from pathlib import Path
import struct
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


class KittyTabScrollTests(unittest.TestCase):
    def test_queued_presses_use_the_original_window_and_local_coordinates(self):
        spec = importlib.util.spec_from_file_location(
            "observer", Path(__file__).resolve().parents[1] / "scripts/kitty-tab-scroll.py",
        )
        observer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(observer)

        def press(button, window, x, y, event_type=4):
            # X11 core event: root coordinates differ from window coordinates under i3.
            return struct.pack(
                "=BBHIIIIhhhhHBB", event_type, button, 1, 42, 1, window, 0,
                x + 300, y + 60, x, y, 0, 1, 0,
            )

        queued = b"".join([
            press(5, 0x101, 500, 100),  # pane
            press(4, 0x102, 50, 20),    # sidebar in another window
            press(1, 0x102, 50, 20),    # left button
            press(4, 0x102, 50, 20, event_type=0x84),  # SendEvent
            press(4, 0x201, 50, 20),    # another client's window (grab)
        ])
        with patch.object(observer, "output", return_value="123") as output, \
                patch.object(Path, "resolve", return_value=Path("/bin/kitty")):
            observer.handle_events(queued, client=0x100, id_mask=0xF00)
        remote = ("kitten", "@", "--to", "unix:@mykitty-123", "kitten", str(observer.KITTEN))
        self.assertEqual(output.call_args_list, [
            call("xdotool", "getwindowpid", "257"),
            call(*remote, "257", "500", "100", "1"),
            call("xdotool", "getwindowpid", "258"),
            call(*remote, "258", "50", "20", "-1"),
        ])

    def test_scroll_only_inside_the_visible_target_tab_bar(self):
        handler = ModuleType("kittens.tui.handler")
        handler.result_handler = lambda **kwargs: lambda fn: fn
        native = ModuleType("kitty.fast_data_types")
        native.is_tab_bar_visible = Mock(return_value=True)
        bounds = SimpleNamespace(left=0, top=10, right=800, bottom=30)
        native.viewport_for_window = lambda _id: (None, bounds)
        utils = ModuleType("kitty.utils")
        utils.platform_window_id = lambda id: id + 100
        spec = importlib.util.spec_from_file_location(
            "scroll_tabs", Path(__file__).resolve().parents[1] / "kitty/scroll-tabs.py",
        )
        kitten = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {
            "kittens.tui.handler": handler,
            "kitty.fast_data_types": native,
            "kitty.utils": utils,
        }):
            spec.loader.exec_module(kitten)

        other, target = Mock(os_window_id=1), Mock(os_window_id=2)
        boss = SimpleNamespace(os_window_map={1: other, 2: target})
        for xid, x, y, visible, delta, expected in [
            (102, 0, 10, True, -1, -1),
            (102, 799, 29, True, 1, 1),
            (102, 100, 9, True, 1, None),
            (102, 100, 30, True, 1, None),
            (102, 800, 20, True, 1, None),
            (102, 100, 20, False, 1, None),
            (999, 100, 20, True, 1, None),
        ]:
            with self.subTest(xid=xid, x=x, y=y, visible=visible, delta=delta):
                target.next_tab.reset_mock()
                native.is_tab_bar_visible.return_value = visible
                kitten.handle_result(
                    ["scroll-tabs.py", *map(str, (xid, x, y, delta))], "", 0, boss,
                )
                if expected is None:
                    target.next_tab.assert_not_called()
                else:
                    target.next_tab.assert_called_once_with(expected)
                other.next_tab.assert_not_called()


if __name__ == "__main__":
    unittest.main()

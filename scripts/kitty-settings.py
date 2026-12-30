"""Kitten: the settings window that the sidebar's gear button opens.

It sends each choice to kitty_tab_spinner.py as a user variable, which applies it at once.
"""
from base64 import standard_b64encode
import sys

from kittens.tui.handler import Handler
from kittens.tui.loop import Loop, MouseButton
from kittens.tui.operations import MouseTracking, styled
from kitty.fast_data_types import Color

SORTS = [
    ("manual", "Manual", "Your own order"),
    ("tag", "Tag", "Projects from A to Z"),
    ("status", "Status", "Finished, PRs, working, the rest"),
    ("title", "Title", "A to Z, ignoring the tag"),
    ("opened", "Opened", "Oldest first"),
]
# The number of lines above the choices.
TOP = 3
# As the sidebar's active tab.
SELECTED = Color(0x34, 0x3B, 0x46)


class Settings(Handler):
    mouse_tracking = MouseTracking.buttons_only

    def __init__(self, sort):
        self.chosen = self.selected = [name for name, *_ in SORTS].index(sort)

    def initialize(self):
        self.cmd.set_window_title("Kitty settings")
        self.cmd.set_cursor_visible(False)
        # A wrapped line would shift the rows below it.
        self.cmd.set_line_wrapping(False)
        self.draw()

    @Handler.atomic_update
    def draw(self):
        lines = ["Kitty settings", "", styled("Sort tabs", bold=True)]
        for row, (_, label, detail) in enumerate(SORTS):
            mark = "●" if row == self.chosen else "○"
            lines.append(styled(f" {mark} {label:8}{styled(detail, dim=True)} ",
                                bg=SELECTED if row == self.selected else None))
        lines += ["", styled("Click, or ↑ ↓ and Enter. Esc or q to close.", dim=True)]
        # In a short pane, skip the first lines as needed to show the selected choice.
        rows = self.screen_size.rows
        self.skipped = max(0, TOP + self.selected + 1 - rows)
        self.cmd.clear_screen()
        self.write("\r\n".join(lines[self.skipped:self.skipped + rows]))

    def choose(self, row):
        self.chosen = self.selected = row
        value = standard_b64encode(SORTS[row][0].encode()).decode()
        self.write(f"\x1b]1337;SetUserVar=sort_tabs={value}\a")
        self.draw()

    def on_resize(self, screen_size):
        super().on_resize(screen_size)
        self.draw()

    def on_click(self, event):
        row = event.cell_y + self.skipped - TOP
        if event.buttons == MouseButton.LEFT and 0 <= row < len(SORTS):
            self.choose(row)

    def on_key(self, key_event):
        if key_event.matches("esc"):
            self.quit_loop(0)
        elif key_event.matches("enter"):
            self.choose(self.selected)
        elif key_event.matches("up") or key_event.matches("down"):
            step = 1 if key_event.matches("down") else -1
            self.selected = (self.selected + step) % len(SORTS)
            self.draw()

    def on_text(self, text, in_bracketed_paste=False):
        if text == "q":
            self.quit_loop(0)


def main(args):
    if len(args) < 2:
        print("Open Kitty settings from the gear in the tab sidebar.")
        if sys.stdin.isatty():
            input("Press Enter to close.")
        return
    Loop().loop(Settings(args[1]))

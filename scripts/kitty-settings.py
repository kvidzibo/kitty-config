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
    ("status", "Status", "Finished, PRs, jobs, working, the rest"),
    ("title", "Title", "A to Z, ignoring the tag"),
    ("opened", "Opened", "Oldest first"),
    ("added", "Added", "Oldest Pinote task first"),
    ("waiting", "Waiting", "Agent stopped longest ago first"),
]
DESCENDING = {
    "tag": "Untagged, then projects from Z to A",
    "status": "No icon, working, jobs, PRs, finished",
    "title": "Z to A, ignoring the tag",
    "opened": "Newest first",
    "added": "No task, then newest Pinote task first",
    "waiting": "Working or never ran, then stopped most recently",
}
NONE = ("", "None", "Keep the current order within ties")
# As the sidebar's active tab.
SELECTED = Color(0x34, 0x3B, 0x46)


class Settings(Handler):
    mouse_tracking = MouseTracking.buttons_only

    def __init__(self, sort):
        self.primary, _, self.secondary = sort.partition(",")
        self.selected = ("Primary", self.primary.removesuffix(":desc"))

    def initialize(self):
        self.cmd.set_window_title("Kitty settings")
        self.cmd.set_cursor_visible(False)
        # A wrapped line would shift the rows below it.
        self.cmd.set_line_wrapping(False)
        self.draw()

    @Handler.atomic_update
    def draw(self):
        lines = ["Kitty settings: Sort tabs"]
        self.choices = {}
        selected_row = 0
        groups = [("Primary", self.primary, SORTS)]
        if self.primary != "manual":
            primary = self.primary.removesuffix(":desc")
            others = [sort for sort in SORTS if sort[0] not in ("manual", primary)]
            groups.append(("Secondary", self.secondary, [NONE, *others]))
        for group, chosen, sorts in groups:
            lines += ["", styled(f"{group} sort", bold=True)]
            descending = chosen.endswith(":desc")
            chosen = chosen.removesuffix(":desc")
            for name, label, detail in sorts:
                choice = group, name
                self.choices[len(lines)] = choice
                if choice == self.selected:
                    selected_row = len(lines)
                mark = "●" if name == chosen else "○"
                direction = ""
                if name == chosen and name in DESCENDING:
                    direction = "↓ Descending  " if descending else "↑ Ascending   "
                    if descending:
                        detail = DESCENDING[name]
                lines.append(styled(f" {mark} {label:8}{direction}{styled(detail, dim=True)} ",
                                    bg=SELECTED if choice == self.selected else None))
        lines += ["", styled("Click, or ↑ ↓ and Enter. Esc or q to close.", dim=True),
                  styled("Choose the active sort again to reverse it.", dim=True)]
        # In a short pane, skip the first lines as needed to show the selected choice.
        rows = self.screen_size.rows
        self.skipped = max(0, selected_row + 1 - rows)
        self.cmd.clear_screen()
        self.write("\r\n".join(lines[self.skipped:self.skipped + rows]))

    def choose(self, choice):
        self.selected = choice
        group, name = choice
        current = self.primary if group == "Primary" else self.secondary
        order = name + ":desc" if name == current and name in DESCENDING else name
        if group == "Primary":
            self.primary = order
            if name in ("manual", self.secondary.removesuffix(":desc")):
                self.secondary = ""
        else:
            self.secondary = order
        sort = self.primary + (f",{self.secondary}" if self.secondary else "")
        value = standard_b64encode(sort.encode()).decode()
        self.write(f"\x1b]1337;SetUserVar=sort_tabs={value}\a")
        self.draw()

    def on_resize(self, screen_size):
        super().on_resize(screen_size)
        self.draw()

    def on_click(self, event):
        choice = self.choices.get(event.cell_y + self.skipped)
        if event.buttons == MouseButton.LEFT and choice:
            self.choose(choice)

    def on_key(self, key_event):
        if key_event.matches("esc"):
            self.quit_loop(0)
        elif key_event.matches("enter"):
            self.choose(self.selected)
        elif key_event.matches("up") or key_event.matches("down"):
            step = 1 if key_event.matches("down") else -1
            choices = list(self.choices.values())
            self.selected = choices[(choices.index(self.selected) + step) % len(choices)]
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

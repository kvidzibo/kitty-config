"""Kitten: the settings window that the sidebar's gear button opens. It has no options yet."""
from kittens.tui.handler import Handler
from kittens.tui.loop import Loop


class Settings(Handler):
    def initialize(self):
        self.cmd.set_window_title("Kitty settings")
        self.cmd.set_cursor_visible(False)
        self.draw()

    def draw(self):
        self.cmd.clear_screen()
        self.print("Kitty settings\n")
        self.print("No options yet.\n")
        self.print("Esc or q to close")

    def on_resize(self, screen_size):
        super().on_resize(screen_size)
        self.draw()

    def on_key(self, key_event):
        if key_event.matches("esc"):
            self.quit_loop(0)

    def on_text(self, text, in_bracketed_paste=False):
        if text == "q":
            self.quit_loop(0)


def main(args):
    Loop().loop(Settings())

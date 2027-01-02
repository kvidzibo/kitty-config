"""Remove executable launches and environment overrides from Kitty snapshots."""
import json
import os
import re

# The permanent tab at the top, see kitty/ai_tab_watcher.py.
AI_TITLE = "[AI]"
AI_DIRECTORY = os.path.expanduser("~/AI")
# Pinote's `pinote_alerts` user variable: the queued alerts and the task in work, as "1:2259" or "0".
ALERTS = re.compile(r"([0-9]{1,3})(?::([0-9]{1,7}))?")


def alerts(tab):
    """(queued alerts, task in work or None) of Pinote's alert session; None for other tabs."""
    if tab.name == AI_TITLE:
        return None  # That one has its own place, whatever runs in it.
    for window in tab:
        match = ALERTS.fullmatch(window.user_vars.get("pinote_alerts") or "")
        if match:
            return match.groups()
    return None


def sanitize(text: str) -> str:
    # Kitty's own functions, because it writes arguments with line breaks as $'…', unlike shlex.
    # Imported here, because the tab bar uses only the rest of this file.
    from kitty.session import session_launch_line
    from kitty.utils import shlex_split

    lines = []
    ai_tab = False
    # Whether this tab, and the next one, has nothing but Pinote's alerts tab before it.
    top, next_top = False, True
    for line in text.splitlines():
        if line.startswith("new_tab"):
            top, next_top = next_top, False
            # Only at the top: one detached to another window is ordinary.
            ai_tab = top and line.removeprefix("new_tab").strip() == AI_TITLE
        elif line.startswith("new_os_window"):
            next_top = False
        elif ai_tab and line.startswith("cd "):
            # Restore this tab in its own directory, wherever its shells went.
            line = f"cd {AI_DIRECTORY}"
        if line.split(maxsplit=1)[:1] == ["launch"]:
            tokens = list(shlex_split(line, True))
            kept = ["launch"]
            # Kitty emits its layout identity first, then options, then the command.
            # Stop at the command so command arguments cannot become launch options.
            for token in tokens[1:]:
                if token.startswith("kitty-unserialize-data="):
                    data = json.loads(token.partition("=")[2])
                    kept.append("kitty-unserialize-data=" + json.dumps({"id": data["id"]}))
                elif token.startswith("--cwd="):
                    if not ai_tab:
                        kept.append(token)
                elif token.startswith("--type="):
                    if token.partition("=")[2] in ("overlay", "overlay-main"):
                        kept.append(token)
                elif token.startswith("--var=pinote_alerts="):
                    next_top = top and not ai_tab and bool(ALERTS.fullmatch(token.split("=", 2)[2]))
                elif not token.startswith("--"):
                    break
            line = session_launch_line(kept)
        lines.append(line)
    return "\n".join(lines) + "\n"

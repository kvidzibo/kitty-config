"""Remove executable launches and environment overrides from Kitty snapshots."""
import json
import os
import re
import shlex

# The permanent tab at the top, see kitty/ai_tab_watcher.py.
AI_TITLE = "[AI]"
AI_DIRECTORY = os.path.expanduser("~/AI")
# Pinote's `pinote_alerts` user variable: the queued alerts and the task in work, as "1:2259" or "0".
ALERTS = re.compile(r"([0-9]{1,3})(?::([0-9]{1,7}))?")


def alerts(tab):
    """(queued alerts, task in work or None) of Pinote's alert session; None for other tabs."""
    for window in tab:
        match = ALERTS.fullmatch(window.user_vars.get("pinote_alerts") or "")
        if match:
            return match.groups()
    return None


def sanitize(text: str) -> str:
    lines = []
    tabs = 0
    ai_tab = ai_seen = False
    for line in text.splitlines():
        if line.startswith("new_tab"):
            tabs += 1
            # Only at the top, where just Pinote's alerts tab can precede it: one detached
            # to another window is ordinary.
            ai_tab = tabs <= 2 and not ai_seen and line.removeprefix("new_tab").strip() == AI_TITLE
            ai_seen = ai_seen or ai_tab
        elif ai_tab and line.startswith("cd "):
            # Restore this tab in its own directory, wherever its shells went.
            line = f"cd {AI_DIRECTORY}"
        if line.split(maxsplit=1)[:1] == ["launch"]:
            tokens = shlex.split(line)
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
                elif not token.startswith("--"):
                    break
            line = shlex.join(kept)
        lines.append(line)
    return "\n".join(lines) + "\n"

"""Remove executable launches and environment overrides from Kitty snapshots."""
import json
import os
import shlex
import sys

# The permanent first tab, see kitty/ai_tab_watcher.py.
AI_TITLE = "[AI]"
AI_DIRECTORY = os.path.expanduser("~/AI")


def sanitize(text: str) -> str:
    lines = []
    tabs = 0
    ai_tab = False
    for line in text.splitlines():
        if line.startswith("new_tab"):
            tabs += 1
            # Only the first tab: one detached to another window is ordinary.
            ai_tab = tabs == 1 and line.removeprefix("new_tab").strip() == AI_TITLE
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


if __name__ == "__main__":
    sys.stdout.write(sanitize(sys.stdin.read()))

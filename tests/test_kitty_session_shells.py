import json
import shlex
import subprocess
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "kitty-session-shells.py"


def sanitize(session, command=()):
    """Sanitize in Kitty's Python, after adding the line that Kitty writes for a command."""
    return subprocess.run(["kitty", "+runpy", """
import runpy, sys
from kitty.session import session_launch_line
session = sys.stdin.read()
if sys.argv[2:]:
    session += session_launch_line(sys.argv[2:])
sys.stdout.write(runpy.run_path(sys.argv[1])["sanitize"](session))
""", str(MODULE_PATH), *command], input=session, capture_output=True, text=True, check=True).stdout


class KittySessionShellsTests(unittest.TestCase):
    def test_sanitize_removes_launch_shell_details(self):
        session = "\n".join(
            [
                "new_tab",
                "cd /tmp",
                "set_layout_state \"{}\"",
                "launch "
                + shlex.join(
                    [
                        'kitty-unserialize-data={"id": 2,"cmd_at_shell_startup":"pi"}',
                        "--cwd=/tmp/a b",
                        "--env=SECRET=value",
                        "--hold",
                        "node",
                        "pi",
                        "--session",
                        "path",
                    ]
                ),
                "launch " + shlex.join(["--cwd=/tmp/plain", "bash"]),
            ]
        )

        sanitized = sanitize(session)
        lines = sanitized.splitlines()

        self.assertEqual(lines[:3], ["new_tab", "cd /tmp", 'set_layout_state "{}"'])
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[4], "launch --cwd=/tmp/plain")

        tokens = shlex.split(lines[3])
        self.assertEqual(tokens[0], "launch")
        self.assertEqual(tokens[2], "--cwd=/tmp/a b")
        self.assertEqual(len(tokens), 3)
        metadata_key, metadata_value = tokens[1].split("=", 1)
        self.assertEqual(metadata_key, "kitty-unserialize-data")
        metadata = json.loads(metadata_value)
        self.assertEqual(metadata["id"], 2)
        self.assertNotIn("cmd_at_shell_startup", metadata)

    def test_arguments_with_line_breaks(self):
        # Kitty quotes these as $'…'.
        launch = ["launch", "--cwd=/tmp/it's\na b", "sh", "-c", "read x", "sh", "Fix it\n- it doesn't work"]
        self.assertEqual(sanitize("new_tab\n", launch), "new_tab\nlaunch $'--cwd=/tmp/it\\'s\\u000aa b'\n")

    def test_ai_tab_restores_in_its_own_directory(self):
        # A second tab with that name, detached to another window, is ordinary.
        others = "new_tab other\ncd /tmp\nlaunch --cwd=/usr\nnew_os_window\nnew_tab [AI]\ncd /tmp\nlaunch\n"
        self.assertEqual(
            sanitize("new_tab [AI]\ncd /tmp\nlaunch\nlaunch --cwd=/usr\n" + others),
            f"new_tab [AI]\ncd {Path.home() / "AI"}\nlaunch\nlaunch\n" + others,
        )
        # Pinote's alerts tab can come first.
        first, ai = "new_tab work\ncd /tmp\nlaunch\n", "new_tab [AI]\ncd /tmp\nlaunch\n"
        alerts = first.replace("launch", "launch --var=pinote_alerts=0")
        self.assertEqual(sanitize(alerts + ai),
                         first + f"new_tab [AI]\ncd {Path.home() / "AI"}\nlaunch\n")
        for before in (first, alerts + "new_os_window\n", alerts.replace("alerts=0", "alerts=x")):
            self.assertTrue(sanitize(before + ai).endswith(ai))


if __name__ == "__main__":
    unittest.main()

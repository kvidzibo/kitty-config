# kitty-config

Personal [Kitty](https://sw.kovidgoyal.net/kitty/) setup: configuration, session
persistence, named tabs, split navigation, link previews and an agent status
indicator in the tab bar.

Linux only. Verified on Kitty 0.51.1; some features patch Kitty internals and
may break on other versions.

## Contents

- `kitty/kitty.conf`, `kitty/tabs-left.conf`, `kitty/tabs-top.conf` — configuration
- `kitty/open-actions.conf` — previews for clicked file links
- `persist_kitty_session` — launcher that saves and restores the tab layout
- `kitty_persist.desktop` — application menu entry for the launcher
- `new_named_tab.py`, `detach_named_tab.py`, `focus_or_tab.py`, `move_or_tab.py` — kittens
- `kitty_tab_spinner.py` — tab titles with agent status and working time, and tab sorting;
  installed as `tab_bar.py`
- `fonts/KittyTabPie.ttf` — extra icons for that indicator; `fonts/build_tab_pie.py` rebuilds it
- `kitty/session_watcher.py`, `kitty/new_tab_title_watcher.py`, `kitty/ai_tab_watcher.py` — watchers
  loaded by the launcher
- `scripts/` — preview helpers, link kittens, settings window, tab scrolling, Thunar helper

## Requirements

- Kitty 0.51+ with `kitty` and `kitten` on `PATH`
- [Hack Nerd Font](https://www.nerdfonts.com/): the `Hack Nerd Font Mono` family (terminal font) and
  `Hack Nerd Font` (larger tab status icons)
- `fontconfig` (`fc-cache`) to install the bundled tab icon font
- Previews: `glow`, `less` (with `--header`), ImageMagick (`magick`); `rsvg-convert` for SVG
- Tab scrolling (X11 only): `xdotool`, `libX11`, `libXtst` and the X server's RECORD extension

## Install

Clone anywhere, then link the files into `~/.config/kitty`. The commands replace
existing files with the same names, so back up your own `kitty.conf`,
`open-actions.conf` and `tab_bar.py` first. Move an existing
`~/.config/kitty/scripts` directory aside; the link fails rather than nest inside it.

```bash
cd kitty-config
mkdir -p ~/.config/kitty ~/.local/bin ~/.local/share/applications ~/.local/share/fonts
ln -sfn "$PWD/kitty/"{kitty,tabs-left,tabs-top,open-actions}.conf ~/.config/kitty/
ln -sfn "$PWD/"{new_named_tab,detach_named_tab,focus_or_tab,move_or_tab}.py ~/.config/kitty/
ln -sfnT "$PWD/kitty_tab_spinner.py" ~/.config/kitty/tab_bar.py
ln -sfnT "$PWD/scripts" ~/.config/kitty/scripts
ln -sfn "$PWD/persist_kitty_session" ~/.local/bin/
ln -sfn "$PWD/kitty_persist.desktop" ~/.local/share/applications/
ln -sfn "$PWD/fonts/KittyTabPie.ttf" ~/.local/share/fonts/
fc-cache -f ~/.local/share/fonts
```

Restart Kitty after installing the font. Without it, half of the working
indicator's frames show as missing-glyph boxes.

For [Pinote](https://github.com/kvidzibo/pinote)'s field icons in Pi's footer,
also link `pi/fonts/PinoteIcons.ttf` from a Pinote checkout, then run `fc-cache`
again; `kitty.conf` maps its range:

```bash
ln -sfn /path/to/pinote/pi/fonts/PinoteIcons.ttf ~/.local/share/fonts/
```

For [pi-review](https://github.com/kvidzibo/pi-review)'s larger review bubble,
install its font and optional mapping together, then restart Kitty. Without the
mapping, the bubble uses `Hack Nerd Font`.

```bash
cp /path/to/pi-review/fonts/PiReviewIcons.ttf ~/.local/share/fonts/
fc-cache -f ~/.local/share/fonts
cp /path/to/pi-review/fonts/pi-review.conf ~/.config/kitty/
```

Start Kitty with `~/.local/bin/persist_kitty_session` instead of `kitty` (the
bare name works when `~/.local/bin` is on `PATH`), or pick **Kitty (persist)**
in an application launcher; that entry needs `~/.local/bin` on `PATH`. The watchers and the
session saver load only through this launcher, so Kitty instances started any
other way never overwrite the saved layout. Run one launcher instance at a time:
every instance saves to the same file, and the last save wins.

Kitty reloads `kitty.conf` automatically; **Ctrl+Shift+F5** reloads it manually.
Restart Kitty through the launcher after changing a watcher or
`allow_remote_control`; a reload does not apply either.

## Sessions

The layout is saved to `~/.config/kitty/main.session` and restored on startup.
That file is local state and is not tracked here. On first start it does not
exist; Kitty logs a warning and opens one tab.

- Saved: tabs, split layouts and working directories.
- Not saved: commands and launch environment overrides (which can contain
  credentials). Restored panes open the default shell. **Shift+click** previews are
  not saved either, so closing the main window before them keeps its layout.
- Layout, tab, pane, focus and command-completion events trigger a save after
  5 seconds. A save also runs every five minutes, on Kitty's **Quit** action, and
  when the desktop closes the window or a signal such as SIGTERM ends Kitty while a
  change waits to be saved. That last case wraps Kitty's internal
  `Boss.on_os_window_closed`, which a Kitty update may break.
- Reading the process list and writing the file can take seconds on a busy system, so
  other processes (`ps` and `scripts/kitty-session-write.py`) do that while Kitty keeps
  running. Quitting or closing an OS window still waits until pending changes are
  saved, as does a save for which no process can be started. Tab bar redraws, such as
  each frame of the working icon, do not trigger a save.
- `~/.local/state/kitty-config/session.log` lists what triggered each save, how long it
  took, whether the file changed, its number of tabs and how long Kitty was blocked, if
  not all the time. It also lists each restore, with its number of tabs or its failure.
- Directory updates on command completion need Kitty shell integration.
- Closing the last pane keeps the last nonempty snapshot. Crashes, forced
  kills and the X server exiting cannot trigger a final save, so they lose the changes
  of the last 5 seconds, or more if the disk was too busy to finish a save.

If Kitty cannot read the file, for example after a manual edit or a Kitty update, it opens
a tab with the error and starts with a new layout. The unreadable file is kept next to it as
`main.session.invalid-<date>-<time>`, with the time of its last change, and is never
deleted. To restore it:

1. Correct the line named in the error. To check the result, open it in a Kitty that does
   not save: `kitty --session ~/.config/kitty/main.session.invalid-<date>-<time>`.
2. Quit Kitty, because it saves its current layout on exit.
3. From another terminal, copy the corrected file to `~/.config/kitty/main.session`.
4. Start Kitty through the launcher.

## AI tab

The main (first) OS window always starts with an `[AI]` tab in `~/AI`. If you close,
rename or move it, Kitty reopens it, or restores its name and place. In the sidebar,
Pinote's alerts tab can come before it (see [Agent status
indicator](#agent-status-indicator)). Closing it when no other tab is left closes the
window. Snapshots save all its panes in that directory, even if their shells moved
elsewhere. Change `AI_TITLE` and `AI_DIRECTORY` in `scripts/kitty-session-shells.py` for
another name or directory; an already saved tab moves to a new directory on the second
restart.

## Keys

| Key | Action |
|---|---|
| **Alt+R** / **Alt+D** | Split right / down, in the directory of the active pane's oldest foreground process |
| **Alt+T** | New named tab in that same directory |
| **Ctrl+Shift+T** | New named tab in Kitty's default directory |
| **Ctrl+Alt+T** | Move the focused pane to a new named tab |
| **Ctrl+Alt+W** | Move the tab to a new OS window |
| **Ctrl+Alt+R**, **Alt+Shift+R** | Rename the tab |
| Move the pointer into a pane | Focus that pane without clicking |
| **Alt+arrows/HJKL** | Focus the neighbouring pane; at the edge, switch tab |
| **Ctrl+Alt+arrows** | Move the pane; at the edge, move the tab |
| **Alt+I** | Pick an image path on screen and preview it in an overlay |
| **Shift+Enter** | Send ESC+CR (newline instead of submit in agent CLIs) |

New tabs ask for a name; an empty name keeps Kitty's default title. Detaching
a pane suggests its directory name. Tabs opened by double-clicking empty tab-bar space
or the **+** button ask for a name too.

Tab switching and moving at the edge follow the tab bar axis: up/down for side
bars, left/right for top and bottom bars.

## Tab bar position

`kitty.conf` includes `tabs-left.conf` (sidebar) or `tabs-top.conf`. Change the
`include` line and restart Kitty to switch. In the sidebar, `tab_title_max_length`
also sets its width. Left and right tab bars need Kitty 0.48+; multi-line titles
need a newer release (verified on 0.51.1).

## Links and previews

Clicked file links open in a purple, read-only preview tab named after the file,
with the full source path pinned at the top.

| Link | Preview |
|---|---|
| `.md` | Formatted Markdown (Glow + `less`); **q** closes |
| `.diff`, `.patch`, `.ansi` | `less -R`; **q** closes |
| Other plain text, files named `admin-password` | `less`; **q** closes |
| Images | Zoom with scroll or **+/−**, pan with drag or arrows, **0** fits; **q**, **Esc** or right-click closes |
| `.html`, `.htm` | Default browser |

For a coloured diff, link the output of
`git diff --color=always BASE HEAD > /tmp/review.diff.ansi`.

| Click | Result |
|---|---|
| **Alt+click** | Open and focus the preview tab |
| **Ctrl+click** (also with Alt or Shift) | Open the tab in the background |
| **Shift+click** (also with Alt) | Open in a separate preview-only window, reused for later previews |
| **Middle-click** | Paste the selection, even when an application captures the mouse |

`kitty.conf` adds `~/.config/kitty/scripts` to `exe_search_path`, so launch
commands find the preview helpers by name.

## Agent status indicator

Each tab shows a fixed-width icon, at the right edge of the sidebar or the start
of a top-bar title:

- An amber pie that fills clockwise, then empties clockwise, while an agent
  works: a pane reports indeterminate progress (OSC 9;4) or shows Codex's
  working title.
- A blue clock, its hand stepping twice a second, when the agent has finished its
  turn but a background job it started is still running, and no other agent in the
  tab is working: a pane reports paused progress (OSC 9;4;4). The agent continues
  when the job ends.
- A green check when the agent and its jobs stop, until you visit the tab. Ready
  means they stopped, not that they succeeded.
- With a [Pinote](https://github.com/kvidzibo/pinote) task that has a pull
  request (`pinote_pr` user variable): a git icon, red for failing checks or
  conflicts, amber for pending, green for passing, purple for merged, grey
  for closed or while there is no current status.

One timer in Kitty animates the pies and clocks of all tabs, so a program only has
to report progress when it changes, and again within a minute: Kitty clears a
silent status after 60 seconds. Codex's title changes animate its pie.

In the sidebar, a leading `[project]` tag starts the status line. The tab's
Pinote task ID (`pinote_task` user variable) sits left of the icon as `#123`, in
the icon's colour; grey without a current status. The time agents have worked in
the latest turn sits left of the ID, and the rest of the title goes below. In
the top bar the ID follows the icon, then the rest, on one line. The time counts
while the pie shows, in italics as `0:01`, `12:05` or `1:24:05`, amber while it
runs and grey when it stops. It restarts when work resumes after a pause of five
seconds or more; shorter ones, such as for compaction, continue the turn. It
refreshes when Kitty redraws the tab bar, about once a second while Pi works.

The tab of Pinote's alert session (`pinote_alerts` user variable, from pi-note
0.152.0) shows a robot, unless its name has a `[tag]`, and `+2` while two more
alerts are queued. Its task ID is the one whose alert is in work. Pinote's
**Alert tab name** setting names the tab; `[AI]` is taken, so a tab with that name
is not pinned as the alerts tab.

The sidebar's last line counts your open tabs, then the tabs showing each icon.
Tabs without an icon count only towards the total. The summary hides when the
tabs need its space. Kitty has no sidebar footer, so `kitty_tab_spinner.py`
wraps its internal `TabBar.update_vertical`, which a Kitty update may break.

Click the gear left of the count to open the settings window over the active
pane; click it again, or press Esc or q, to close it. The gear hides with the
summary. Its click handling wraps Kitty's internal
`TabManager.handle_tab_bar_mouse`, which a Kitty update may break too.

Choose a **Primary sort** to order tabs and an optional **Secondary sort** to
break ties. Click an active sort again or press Enter on it to switch between
**↑ Ascending** and **↓ Descending**. For example, choose Tag ↑ and Opened ↓
to list projects alphabetically with the newest tabs first in each project, or
Status ↑ and Waiting ↑ to put the finished tab that has waited longest on top.
Choose None to remove the secondary sort, or Manual to turn off both.

Changes apply immediately, including as tabs open, change status or get renamed.
The default directions are:

| Order | Tabs |
|---|---|
| **Manual** | Your own order |
| **Tag** | `[project]` tags from A to Z, then tabs without one |
| **Status** | Finished, pull requests from failing to closed, running jobs, working, then tabs without an icon |
| **Title** | A to Z, ignoring the tag |
| **Opened** | Oldest first; after a restart, the saved order |
| **Added** | Oldest Pinote task first, by task ID, then tabs without one |
| **Waiting** | Agent stopped longest ago first, then tabs where it works or never ran |

The sorts leave out the **Pinned tabs**: the [`[AI]` tab](#ai-tab) and the tab of
[Pinote's alert session](https://github.com/kvidzibo/pinote/blob/main/docs/electron.md#alert-session)
while that is open. They stay on top, also with Manual. Choose one to move it up;
the alerts tab comes first by default. Tabs tied on both keys keep their order, so you can still move them among themselves. With Status or Waiting at
either level, the active tab's own changes move it only once you leave it. Choosing
Manual does not restore your previous order.

Turn on **Questions on top** to keep tabs whose name ends in `?` directly below
the pinned tabs, also with Manual. The chosen sort still orders them among
themselves. It is off by default.

The pinned order, Questions on top, both keys and directions are saved in
`~/.config/kitty/settings.json`; an existing single sort stays in effect as the
primary sort.

Completion bells mark the pane for attention. For Codex CLI, set under `[tui]`
in `~/.codex/config.toml`:

```toml
terminal_title = ["app-name", "spinner", "status", "project"]
notifications = ["approval-requested", "agent-turn-complete"]
notification_method = "bel"
notification_condition = "always"
```

Unread indicators, working times and the Waiting order are kept in memory and reset
when Kitty reloads.

## Mouse-wheel tab switching (X11)

`scripts/kitty-tab-scroll.py` switches tabs when the pointer is over the tab
bar: wheel up for the previous tab, wheel down for the next, wrapping at either
end. It observes wheel presses without grabbing them. Each press uses the window
and coordinates where it happened, so moving into the sidebar after a fast scroll
in a pane won't switch tabs. Smooth touchpad scrolling is not guaranteed.

```bash
kitty +launch ~/.config/kitty/scripts/kitty-tab-scroll.py   # Ctrl+C stops it
```

For i3 startup, link the snippet and restart i3 in place (`i3-msg restart`; a
config reload does not run it). Your i3 config must load the
directory with `include ~/.config/i3/config.d/*.conf`; otherwise copy the
snippet's `exec_always` line into it. One observer runs per user and display, so
repeated restarts do not start duplicates. After updating the script, stop the
old observer before restarting i3, or log out and back in.

```bash
mkdir -p ~/.config/i3/config.d
ln -sfn "$PWD/kitty/tab-scroll.i3.conf" ~/.config/i3/config.d/kitty-tab-scroll.conf
```

## Thunar: Open Terminal Here

Set the custom action command in `~/.config/Thunar/uca.xml` to the absolute path
of the helper, keeping the directory condition and `*` pattern. Keep the quotes
if the path contains spaces:

```text
"/path/to/kitty-config/scripts/thunar-kitty-tab.sh" %f
```

It opens and focuses a new Kitty tab in the chosen folder, titled with the
folder name, in the Kitty instance on the same X11 display. With no reachable
instance there it opens one new Kitty window without restoring saved tabs. A set
`KITTY_LISTEN_ON` names the instance instead; if that one is unreachable, the
helper fails. Restart Thunar if the menu still runs the old
command.

## Remote control

`kitty.conf` sets `allow_remote_control socket-only` and `listen_on unix:@mykitty`; Kitty
appends its process ID, giving `unix:@mykitty-<pid>`. The session saver, tab
scrolling and Thunar helper rely on this socket name.

Requests are accepted only through that socket. Programs that merely write to a
Kitty window, such as ones on a remote host over SSH, cannot control Kitty;
local processes that can reach the socket can read and control every pane. A
running Kitty keeps its previous policy until it is quit and restarted. See
Kitty's [remote control documentation](https://sw.kovidgoyal.net/kitty/remote-control/).

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
bash tests/kitty-image-overlay.bash
```

The tests need `kitty` on `PATH` and the system's Python 3.12 or later, but no packages.
Python builds from uv can lack `os.memfd_create`, which the session saver uses. Most tests
mock Kitty's Python modules; some run `kitty +runpy`.

## License

[MIT](LICENSE). `fonts/KittyTabPie.ttf` holds mirrored circle-slice glyphs from
[Material Design Icons](https://github.com/Templarian/MaterialDesign), taken
from Hack Nerd Font and licensed under
[Apache-2.0](fonts/LICENSE-Apache-2.0.txt).

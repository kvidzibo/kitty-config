"""Observe X11 wheel events without grabbing or redirecting mouse input."""

import ctypes as ct
import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import tempfile


KITTEN = Path(__file__).resolve().parents[1] / "kitty/scroll-tabs.py"


def output(*command):
    return subprocess.check_output(
        command, text=True, stderr=subprocess.DEVNULL, timeout=1,
    ).strip()


def scroll(button, xid, x, y):
    try:
        xid = str(xid)
        pid = int(output("xdotool", "getwindowpid", xid))
        if Path(f"/proc/{pid}/exe").resolve(strict=True).name != "kitty":
            return
        output(
            "kitten", "@", "--to", f"unix:@mykitty-{pid}", "kitten",
            str(KITTEN), xid, str(x), str(y), "-1" if button == 4 else "1",
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        # Windows can disappear, or belong to a Kitty without remote control.
        pass


# X11/extensions/record.h. Kitty's embedded Python has ctypes, but not python-xlib.
class ExtRange(ct.Structure):
    _fields_ = [("major", ct.c_ubyte * 2), ("minor", ct.c_ushort * 2)]


class RecordRange(ct.Structure):
    _fields_ = [
        ("core_requests", ct.c_ubyte * 2), ("core_replies", ct.c_ubyte * 2),
        ("ext_requests", ExtRange), ("ext_replies", ExtRange),
        ("delivered_events", ct.c_ubyte * 2), ("device_events", ct.c_ubyte * 2),
        ("errors", ct.c_ubyte * 2), ("client_started", ct.c_int), ("client_died", ct.c_int),
    ]


class InterceptData(ct.Structure):
    _fields_ = [
        ("id_base", ct.c_ulong), ("server_time", ct.c_ulong), ("client_seq", ct.c_ulong),
        ("category", ct.c_int), ("client_swapped", ct.c_int),
        ("data", ct.c_void_p), ("data_len", ct.c_ulong),
    ]


# Core ButtonPress wire format: type, detail, event window, event-relative x/y.
BUTTON_PRESS = 4
BUTTON_EVENT = struct.Struct("=BB10xI8xhh4x")


def handle_events(data, client, id_mask):
    for event, button, xid, x, y in BUTTON_EVENT.iter_unpack(data):
        # Ignore synthetic events and copies delivered to a grabbing window manager.
        if event == BUTTON_PRESS and button in (4, 5) and xid & id_mask == client:
            scroll(button, xid, x, y)


def observe():
    # Raw input has no coordinates. Record delivered presses instead: even if
    # remote control falls behind, each notch keeps its original window and point.
    try:
        x11 = ct.CDLL("libX11.so.6")
        record = ct.CDLL("libXtst.so.6")
    except OSError as exc:
        raise SystemExit(str(exc)) from exc
    x11.XOpenDisplay.restype = ct.c_void_p
    record.XRecordIdBaseMask.restype = ct.c_ulong
    record.XRecordCreateContext.restype = ct.c_ulong
    record.XRecordFreeData.restype = None
    display = ct.c_void_p(x11.XOpenDisplay(None))
    if not display:
        raise SystemExit("Cannot open X11 display")
    try:
        id_mask = record.XRecordIdBaseMask(display)
        all_clients = ct.c_ulong(3)  # XRecordAllClients
        events = RecordRange()
        events.delivered_events[:] = BUTTON_PRESS, BUTTON_PRESS
        ranges = ct.pointer(events)
        context = record.XRecordCreateContext(display, 0, ct.byref(all_clients), 1, ct.byref(ranges), 1)
        if not context:
            raise SystemExit("Cannot create X11 RECORD context")

        @ct.CFUNCTYPE(None, ct.c_void_p, ct.POINTER(InterceptData))
        def receive(_closure, ptr):
            try:
                item = ptr.contents
                if item.category == 0 and not item.client_swapped:  # XRecordFromServer
                    data = ct.string_at(item.data, item.data_len * 4)
                    handle_events(data, item.id_base, id_mask)
            finally:
                record.XRecordFreeData(ptr)

        # Let Ctrl+C interrupt the blocking Xlib call even when the mouse is idle.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        if not record.XRecordEnableContext(display, ct.c_ulong(context), receive, None):
            raise SystemExit("Cannot observe X11 button presses")
    finally:
        x11.XCloseDisplay(display)


def main():
    display = os.environ.get("DISPLAY", "")
    if not display or os.environ.get("XDG_SESSION_TYPE") == "wayland":
        raise SystemExit("Kitty tab scrolling requires an X11 session.")
    for command in ("xdotool", "kitten"):
        if shutil.which(command) is None:
            raise SystemExit(f"Missing required command: {command}")

    # One observer per user/display, including across i3 restarts.
    display_id = hashlib.sha256(display.removesuffix(".0").encode()).hexdigest()[:12]
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir()))
    with (runtime / f"kitty-tab-scroll-{os.getuid()}-{display_id}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return

        observe()


if __name__ == "__main__":
    main()

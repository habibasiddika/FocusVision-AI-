import ctypes
import ctypes.util
import os
import re
import subprocess

GDBUS_TIMEOUT_SECONDS = 2


def _run(command):
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=GDBUS_TIMEOUT_SECONDS
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _gdbus(destination, object_path, method):
    return _run([
        "gdbus", "call", "--session",
        "--dest", destination,
        "--object-path", object_path,
        "--method", method
    ])


def parse_idle_milliseconds(text):
    if not text:
        return None
    match = re.search(r"uint64\s+(\d+)", text) or re.search(r"\b(\d+)\b", text)
    if match is None:
        return None
    return int(match.group(1)) / 1000.0


def parse_boolean_reply(text):
    if not text:
        return None
    lowered = text.lower()
    if "true" in lowered:
        return True
    if "false" in lowered:
        return False
    return None


class _XScreenSaverInfo(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("til_or_since", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("event_mask", ctypes.c_ulong),
    ]


class LinuxIdleSource:
    def __init__(self):
        self._x11_ready = False
        self._x11_failed = False
        self._x11 = None
        self._xss = None
        self._display = None
        self._info = None
        self._root = None
        self.is_wayland = os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"

    def idle_seconds(self):
        value = parse_idle_milliseconds(_gdbus(
            "org.gnome.Mutter.IdleMonitor",
            "/org/gnome/Mutter/IdleMonitor/Core",
            "org.gnome.Mutter.IdleMonitor.GetIdletime"
        ))
        if value is not None:
            return value

        if self.is_wayland:
            return None
        return self._x11_idle_seconds()

    def _setup_x11(self):
        if self._x11_ready or self._x11_failed:
            return self._x11_ready
        try:
            x11_name = ctypes.util.find_library("X11")
            xss_name = ctypes.util.find_library("Xss")
            if not x11_name or not xss_name or not os.environ.get("DISPLAY"):
                raise OSError("X11 idle detection is not available.")

            self._x11 = ctypes.CDLL(x11_name)
            self._xss = ctypes.CDLL(xss_name)
            self._x11.XOpenDisplay.restype = ctypes.c_void_p
            self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self._x11.XDefaultRootWindow.restype = ctypes.c_ulong
            self._x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self._xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(_XScreenSaverInfo)
            self._xss.XScreenSaverQueryInfo.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XScreenSaverInfo)
            ]

            self._display = self._x11.XOpenDisplay(None)
            if not self._display:
                raise OSError("Could not open the X11 display.")
            self._root = self._x11.XDefaultRootWindow(self._display)
            self._info = self._xss.XScreenSaverAllocInfo()
            self._x11_ready = True
        except Exception:
            self._x11_failed = True
        return self._x11_ready

    def _x11_idle_seconds(self):
        if not self._setup_x11():
            return None
        try:
            ok = self._xss.XScreenSaverQueryInfo(self._display, self._root, self._info)
            if not ok:
                return None
            return self._info.contents.idle / 1000.0
        except Exception:
            return None

    def is_locked(self):
        reply = parse_boolean_reply(_gdbus(
            "org.gnome.ScreenSaver",
            "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver.GetActive"
        ))
        if reply is not None:
            return reply

        session_id = os.environ.get("XDG_SESSION_ID")
        if session_id:
            hint = _run([
                "loginctl", "show-session", session_id,
                "-p", "LockedHint", "--value"
            ])
            if hint is not None:
                return hint.strip().lower() == "yes"
        return False

    def close(self):
        if self._display and self._x11 is not None:
            try:
                self._x11.XCloseDisplay(self._display)
            except Exception:
                pass
        self._display = None
        self._x11_ready = False

import ctypes
import threading
import time
from ctypes import wintypes
from pathlib import Path

class WindowsAppTracker:
    def __init__(self, interval=0.5):
        self.interval = interval
        self.usage_data = {}
        self.current_app = None
        self.last_switch_time = None
        self.paused = False
        self.running = False
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.user32 = ctypes.windll.user32
        self.kernel32 = ctypes.windll.kernel32
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
        ]
        self.kernel32.OpenProcess.restype = wintypes.HANDLE
        self.kernel32.OpenProcess.argtypes = [
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
        ]
        self.kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD)
        ]
        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def get_active_app(self):
        window = self.user32.GetForegroundWindow()
        if not window:
            return None

        process_id = wintypes.DWORD()
        self.user32.GetWindowThreadProcessId(
            window,
            ctypes.byref(process_id)
        )
        if not process_id.value:
            return None

        process = self.kernel32.OpenProcess(
            0x1000,
            False,
            process_id.value
        )
        if not process:
            return None

        try:
            buffer = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buffer))
            success = self.kernel32.QueryFullProcessImageNameW(
                process,
                0,
                buffer,
                ctypes.byref(size)
            )
            return Path(buffer.value).stem if success else None
        finally:
            self.kernel32.CloseHandle(process)

    def record_app(self, app_name):
        now = time.monotonic()
        with self.lock:
            if self.paused:
                return
            if app_name == self.current_app:
                return

            if self.current_app is not None:
                elapsed = now - self.last_switch_time
                self.usage_data[self.current_app] = (
                    self.usage_data.get(self.current_app, 0) + elapsed
                )

            self.current_app = app_name
            self.last_switch_time = now

    def pause(self):
        with self.lock:
            self.paused = True
            if self.current_app is not None and self.last_switch_time is not None:
                elapsed = time.monotonic() - self.last_switch_time
                self.usage_data[self.current_app] = (
                    self.usage_data.get(self.current_app, 0) + elapsed
                )
            self.current_app = None
            self.last_switch_time = None

    def resume(self):
        with self.lock:
            self.paused = False

    def start(self):
        if self.running:
            return

        self.running = True
        self.stop_event.clear()

        def monitor():
            while not self.stop_event.is_set():
                self.record_app(self.get_active_app())
                self.stop_event.wait(self.interval)

        self.thread = threading.Thread(target=monitor, daemon=True)
        self.thread.start()

    def get_usage(self):
        with self.lock:
            result = dict(self.usage_data)
            if self.current_app is not None and self.last_switch_time is not None:
                result[self.current_app] = (
                    result.get(self.current_app, 0)
                    + time.monotonic() - self.last_switch_time
                )
            return result

    def stop(self):
        if not self.running:
            return

        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=2)

        with self.lock:
            if self.current_app is not None and self.last_switch_time is not None:
                elapsed = time.monotonic() - self.last_switch_time
                self.usage_data[self.current_app] = (
                    self.usage_data.get(self.current_app, 0) + elapsed
                )
            self.current_app = None
            self.last_switch_time = None

        self.running = False

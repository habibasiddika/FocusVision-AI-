import sys
import threading
import time

sys.path.append("/usr/lib/python3/dist-packages")

import pyatspi


class LinuxAppTracker:
    def __init__(self):
        self.current_app = None
        self.foreground_app = None
        self.paused = False
        self.last_switch_time = None
        self.usage_data = {}
        self.running = False
        self.lock = threading.Lock()
        self.tracker_thread = None
        self.stop_requested = threading.Event()
        self.ignored_apps = {"mutter-x11-frames", "gnome-shell"}

    def _commit_current_app(self, now=None):
        if self.current_app is None or self.last_switch_time is None:
            return
        if now is None:
            now = time.monotonic()
        elapsed = max(0.0, now - self.last_switch_time)
        self.usage_data[self.current_app] = (
            self.usage_data.get(self.current_app, 0.0) + elapsed
        )
        self.current_app = None
        self.last_switch_time = None

    def handle_event(self, event):
        if self.stop_requested.is_set():
            return
        try:
            app = event.source.parent
            if not app or app.getRoleName() != "application":
                return

            app_name = app.name
            if not app_name:
                return

            now = time.monotonic()
            with self.lock:
                if app_name.lower() in self.ignored_apps:
                    self.foreground_app = None
                    self._commit_current_app(now)
                    return

                self.foreground_app = app_name
                if self.paused:
                    return

                if app_name == self.current_app:
                    return

                self._commit_current_app(now)
                self.current_app = app_name
                self.last_switch_time = now
                print("Active Application:", app_name, flush=True)
        except Exception as error:
            print("Application Event Error:", error, flush=True)

    def pause(self):
        with self.lock:
            self.paused = True
            self._commit_current_app()

    def resume(self):
        with self.lock:
            if not self.paused:
                return
            self.paused = False
            if self.foreground_app is not None:
                self.current_app = self.foreground_app
                self.last_switch_time = time.monotonic()

    def start(self):
        if self.running:
            return

        self.stop_requested.clear()
        self.running = True

        def listen():
            try:
                pyatspi.Registry.registerEventListener(
                    self.handle_event,
                    "window:activate"
                )
                pyatspi.Registry.start()
            except Exception as error:
                print("Application Tracking Error:", error, flush=True)
            finally:
                self.running = False

        self.tracker_thread = threading.Thread(
            target=listen,
            name="FocusVision-Linux-App-Tracker",
            daemon=True
        )
        self.tracker_thread.start()

    def get_usage(self):
        with self.lock:
            result = dict(self.usage_data)
            if self.current_app is not None and self.last_switch_time is not None:
                elapsed = max(0.0, time.monotonic() - self.last_switch_time)
                result[self.current_app] = result.get(self.current_app, 0.0) + elapsed
            return result

    def stop(self):
        self.stop_requested.set()
        with self.lock:
            self._commit_current_app()

        if self.running:
            def stop_registry():
                try:
                    pyatspi.Registry.stop()
                except Exception as error:
                    print("Application Tracker Stop Error:", error, flush=True)

            threading.Thread(
                target=stop_registry,
                name="FocusVision-Linux-Tracker-Stop",
                daemon=True
            ).start()

        self.running = False
        if self.tracker_thread is not None and self.tracker_thread.is_alive():
            self.tracker_thread.join(timeout=1.0)

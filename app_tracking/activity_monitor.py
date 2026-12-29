import sys
import threading
import time

IDLE_THRESHOLD_SECONDS = 60
SAMPLE_INTERVAL_SECONDS = 2.0
SUSPEND_GAP_SECONDS = 10.0

ACTIVE = "active"
IDLE = "idle"


def create_idle_source():
    if sys.platform.startswith("linux"):
        from app_tracking.linux_idle import LinuxIdleSource
        return LinuxIdleSource()
    if sys.platform == "win32":
        from app_tracking.windows_idle import WindowsIdleSource
        return WindowsIdleSource()
    raise RuntimeError("Activity detection is not supported on this operating system.")


class ActivityMonitor:
    def __init__(
        self,
        source=None,
        idle_threshold=IDLE_THRESHOLD_SECONDS,
        interval=SAMPLE_INTERVAL_SECONDS,
        on_state_change=None
    ):
        self.source = source if source is not None else create_idle_source()
        self.idle_threshold = idle_threshold
        self.interval = interval
        self.on_state_change = on_state_change

        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.running = False

        self.active_seconds = 0.0
        self.idle_seconds = 0.0
        self.state = None
        self.measured = False
        self.last_tick = None

    def _read_state(self):
        try:
            if self.source.is_locked():
                return IDLE
            idle_for = self.source.idle_seconds()
        except Exception as error:
            print("Activity Detection Error:", error, flush=True)
            return None
        if idle_for is None:
            return None
        return IDLE if idle_for >= self.idle_threshold else ACTIVE

    def tick(self, now=None, sample=True):
        now = time.time() if now is None else now

        with self.lock:
            elapsed = 0.0 if self.last_tick is None else max(0.0, now - self.last_tick)
            self.last_tick = now
            previous_state = self.state

        if not sample:
            new_state = previous_state
        elif elapsed > SUSPEND_GAP_SECONDS:
            new_state = IDLE
        else:
            new_state = self._read_state()

        changed = False
        with self.lock:
            if new_state == ACTIVE:
                self.active_seconds += elapsed
                self.measured = True
            elif new_state == IDLE:
                self.idle_seconds += elapsed
                self.measured = True

            if sample and new_state is not None and new_state != self.state:
                self.state = new_state
                changed = True

        if changed and self.on_state_change is not None:
            try:
                self.on_state_change(new_state)
            except Exception as error:
                print("Activity Callback Error:", error, flush=True)

    def start(self):
        if self.running:
            return
        self.running = True
        self.stop_event.clear()
        self.last_tick = time.time()
        self.tick()

        self.thread = threading.Thread(
            target=self._loop,
            name="FocusVision-Activity-Monitor",
            daemon=True
        )
        self.thread.start()

    def _loop(self):
        while not self.stop_event.wait(self.interval):
            try:
                self.tick()
            except Exception as error:
                print("Activity Monitor Error:", error, flush=True)

    def stop(self):
        if self.running:
            self.stop_event.set()
            if self.thread is not None and self.thread is not threading.current_thread():
                self.thread.join(timeout=3)
            self.running = False
            self.tick(sample=False)
            close = getattr(self.source, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
        return self.get_totals()

    def get_totals(self):
        with self.lock:
            return {
                "active_seconds": int(self.active_seconds),
                "idle_seconds": int(self.idle_seconds),
                "state": self.state,
                "measured": self.measured
            }

import ctypes
import sys
import types
import unittest
from unittest import mock

from app_tracking import activity_monitor
from app_tracking.activity_monitor import ACTIVE, IDLE, ActivityMonitor
from app_tracking.linux_idle import parse_boolean_reply, parse_idle_milliseconds


class FakeSource:
    def __init__(self):
        self.idle = 0.0
        self.locked = False
        self.closed = False

    def idle_seconds(self):
        return self.idle

    def is_locked(self):
        return self.locked

    def close(self):
        self.closed = True


class ActivityMonitorTests(unittest.TestCase):
    def make(self, **kwargs):
        self.source = FakeSource()
        self.states = []
        monitor = ActivityMonitor(
            source=self.source,
            idle_threshold=60,
            on_state_change=self.states.append,
            **kwargs
        )
        monitor.last_tick = 1000.0
        return monitor

    def test_recent_input_counts_as_active_and_long_pause_as_idle(self):
        monitor = self.make()
        self.source.idle = 5
        monitor.tick(now=1002)
        monitor.tick(now=1004)
        self.source.idle = 90
        monitor.tick(now=1006)
        monitor.tick(now=1008)
        totals = monitor.get_totals()
        self.assertEqual(totals["active_seconds"], 4)
        self.assertEqual(totals["idle_seconds"], 4)
        self.assertEqual(totals["state"], IDLE)
        self.assertTrue(totals["measured"])
        self.assertEqual(self.states, [ACTIVE, IDLE])

    def test_locked_screen_is_idle_even_with_recent_input(self):
        monitor = self.make()
        self.source.idle = 0
        self.source.locked = True
        monitor.tick(now=1002)
        self.assertEqual(monitor.get_totals()["idle_seconds"], 2)
        self.assertEqual(monitor.get_totals()["active_seconds"], 0)

    def test_suspend_gap_is_counted_as_idle(self):
        monitor = self.make()
        self.source.idle = 0
        monitor.tick(now=1002)
        monitor.tick(now=1002 + 3600)
        totals = monitor.get_totals()
        self.assertEqual(totals["active_seconds"], 2)
        self.assertEqual(totals["idle_seconds"], 3600)

    def test_unmeasurable_idle_time_is_not_reported_as_active(self):
        monitor = self.make()
        self.source.idle = None
        monitor.tick(now=1002)
        totals = monitor.get_totals()
        self.assertFalse(totals["measured"])
        self.assertEqual((totals["active_seconds"], totals["idle_seconds"]), (0, 0))
        self.assertEqual(self.states, [])

    def test_clock_going_backwards_never_reduces_time(self):
        monitor = self.make()
        monitor.tick(now=1010)
        monitor.tick(now=900)
        self.assertGreaterEqual(monitor.get_totals()["active_seconds"], 10)

    def test_start_and_stop_run_a_real_thread_and_stop_twice_is_safe(self):
        self.source = FakeSource()
        monitor = ActivityMonitor(source=self.source, interval=0.05)
        monitor.start()
        self.assertTrue(monitor.running)
        import time
        time.sleep(0.3)
        first = monitor.stop()
        second = monitor.stop()
        self.assertFalse(monitor.running)
        self.assertTrue(self.source.closed)
        self.assertEqual(first["active_seconds"], second["active_seconds"])
        self.assertTrue(first["measured"])

    def test_gdbus_output_parsing(self):
        self.assertAlmostEqual(parse_idle_milliseconds("(uint64 4210,)"), 4.21)
        self.assertAlmostEqual(parse_idle_milliseconds("(uint64 0,)"), 0.0)
        self.assertIsNone(parse_idle_milliseconds("(uint64,)"))
        self.assertIsNone(parse_idle_milliseconds(""))
        self.assertIsNone(parse_idle_milliseconds(None))
        self.assertTrue(parse_boolean_reply("(true,)"))
        self.assertFalse(parse_boolean_reply("(false,)"))
        self.assertIsNone(parse_boolean_reply("garbage"))

    def test_unsupported_platform_raises_clear_error(self):
        with mock.patch.object(activity_monitor.sys, "platform", "plan9"):
            with self.assertRaises(RuntimeError):
                activity_monitor.create_idle_source()


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make_event(app_name):
    app = types.SimpleNamespace(name=app_name, getRoleName=lambda: "application")
    return types.SimpleNamespace(source=types.SimpleNamespace(parent=app))


class LinuxTrackerPauseTests(unittest.TestCase):
    def setUp(self):
        self.stub = mock.patch.dict(sys.modules, {"pyatspi": types.ModuleType("pyatspi")})
        self.stub.start()
        sys.modules.pop("app_tracking.linux_tracker", None)
        from app_tracking.linux_tracker import LinuxAppTracker
        self.clock = FakeClock()
        self.patch_time = mock.patch("app_tracking.linux_tracker.time.monotonic", self.clock)
        self.patch_time.start()
        self.tracker = LinuxAppTracker()

    def tearDown(self):
        self.patch_time.stop()
        self.stub.stop()
        sys.modules.pop("app_tracking.linux_tracker", None)

    def test_time_is_not_counted_while_paused(self):
        self.clock.now = 0
        self.tracker.handle_event(make_event("Firefox"))
        self.clock.now = 10
        self.tracker.pause()
        self.clock.now = 110
        self.tracker.resume()
        self.clock.now = 115
        usage = self.tracker.get_usage()
        self.assertAlmostEqual(usage["Firefox"], 15, places=3)

    def test_window_switch_while_paused_starts_counting_on_resume(self):
        self.clock.now = 0
        self.tracker.handle_event(make_event("Firefox"))
        self.clock.now = 5
        self.tracker.pause()
        self.clock.now = 50
        self.tracker.handle_event(make_event("Code"))
        self.assertNotIn("Code", self.tracker.get_usage())
        self.clock.now = 60
        self.tracker.resume()
        self.clock.now = 70
        usage = self.tracker.get_usage()
        self.assertAlmostEqual(usage["Firefox"], 5, places=3)
        self.assertAlmostEqual(usage["Code"], 10, places=3)


class LinuxPassiveApplicationUsageTests(unittest.TestCase):
    def setUp(self):
        self.stub = mock.patch.dict(sys.modules, {"pyatspi": types.ModuleType("pyatspi")})
        self.stub.start()
        sys.modules.pop("app_tracking.linux_tracker", None)
        from app_tracking.linux_tracker import LinuxAppTracker
        self.clock = FakeClock()
        self.patch_time = mock.patch("app_tracking.linux_tracker.time.monotonic", self.clock)
        self.patch_time.start()
        self.tracker = LinuxAppTracker()

    def tearDown(self):
        self.patch_time.stop()
        self.stub.stop()
        sys.modules.pop("app_tracking.linux_tracker", None)

    def test_foreground_movie_time_keeps_accumulating_without_input(self):
        self.clock.now = 0
        self.tracker.handle_event(make_event("Movie Player"))
        self.clock.now = 180
        usage = self.tracker.get_usage()
        self.assertAlmostEqual(usage["Movie Player"], 180, places=3)


class WindowsTrackerPauseTests(unittest.TestCase):
    def test_time_is_not_counted_while_paused(self):
        fake_windll = mock.MagicMock()
        with mock.patch.object(ctypes, "windll", fake_windll, create=True):
            from app_tracking.windows_tracker import WindowsAppTracker
            tracker = WindowsAppTracker()

        clock = FakeClock()
        with mock.patch("app_tracking.windows_tracker.time.monotonic", clock):
            clock.now = 0
            tracker.record_app("Chrome")
            clock.now = 10
            tracker.pause()
            clock.now = 100
            tracker.record_app("Chrome")
            tracker.resume()
            clock.now = 101
            tracker.record_app("Chrome")
            clock.now = 106
            usage = tracker.get_usage()
        self.assertAlmostEqual(usage["Chrome"], 15, places=3)


class WindowsPassiveApplicationUsageTests(unittest.TestCase):
    def test_foreground_movie_time_keeps_accumulating_without_input(self):
        fake_windll = mock.MagicMock()
        with mock.patch.object(ctypes, "windll", fake_windll, create=True):
            from app_tracking.windows_tracker import WindowsAppTracker
            tracker = WindowsAppTracker()

        clock = FakeClock()
        with mock.patch("app_tracking.windows_tracker.time.monotonic", clock):
            clock.now = 0
            tracker.record_app("MoviePlayer")
            clock.now = 180
            usage = tracker.get_usage()
        self.assertAlmostEqual(usage["MoviePlayer"], 180, places=3)


if __name__ == "__main__":
    unittest.main()

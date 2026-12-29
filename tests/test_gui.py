import os
import tempfile
import time
import tkinter
import unittest
from pathlib import Path
from unittest import mock

try:
    import customtkinter as ctk
    import numpy as np
    from PIL import Image
except ModuleNotFoundError as error:
    if error.name in {"customtkinter", "numpy", "PIL"}:
        raise unittest.SkipTest(f"GUI dependency is not installed: {error.name}")
    raise

import main as main_module
import gui.dashboard_page
import gui.procrastination_page
import gui.register_page
import gui.reports_page
import gui.session_page
import gui.verify_page
from app_tracking.activity_monitor import ActivityMonitor as RealActivityMonitor
from database.db_manager import DatabaseManager

PATCHED_MODULES = [
    main_module, gui.dashboard_page, gui.procrastination_page, gui.register_page,
    gui.reports_page, gui.session_page, gui.verify_page,
]
FACE_A = [1.0, 0.0, 0.0, 0.0]
FACE_B = [0.0, 1.0, 0.0, 0.0]
FACE_C = [0.0, 0.0, 1.0, 0.0]
FACE_D = [0.0, 0.0, 0.0, 1.0]


class FakeFaceEngine:
    def __init__(self, embedding=None, error="No face was detected in this photo."):
        self.embedding = embedding
        self.last_error = None
        self.error = error
        self.calls = []

    def create_embedding(self, path):
        self.calls.append(path)
        if self.embedding is None:
            self.last_error = self.error
            return None
        self.last_error = None
        return list(self.embedding)

    def verify_faces(self, path, saved):
        self.calls.append(path)
        self.last_error = self.error
        return getattr(self, "verify_result", None)


class FakeSource:
    def __init__(self):
        self.idle = 0.0

    def idle_seconds(self):
        return self.idle

    def is_locked(self):
        return False


class FakeTracker:
    def __init__(self):
        self.calls = []

    def start(self):
        pass

    def stop(self):
        self.calls.append("stop")

    def pause(self):
        self.calls.append("pause")

    def resume(self):
        self.calls.append("resume")

    def get_usage(self):
        return {"Firefox": 12.4}


def label_texts(widget):
    texts = []
    for child in widget.winfo_children():
        if isinstance(child, ctk.CTkLabel):
            texts.append(str(child.cget("text")))
        texts.extend(label_texts(child))
    return texts


class GuiTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "gui_test.db"

        def factory(*args, **kwargs):
            return DatabaseManager(database_path=self.db_path)

        self.patchers = [mock.patch.object(m, "DatabaseManager", factory) for m in PATCHED_MODULES]
        for patcher in self.patchers:
            patcher.start()

        self.db = DatabaseManager(database_path=self.db_path)
        self.user_id = self.db.register_user_if_unique("Siddik", FACE_A, b"old-photo")["user_id"]
        old_session = self.db.start_session(self.user_id)
        self.db.save_app_usage(old_session, {"Google Chrome": 36})
        self.db.end_session(old_session)

        self.root = None
        self.app = None

    def tearDown(self):
        for widget in (self.app, self.root):
            if widget is not None:
                try:
                    widget.destroy()
                except Exception:
                    pass
        for patcher in self.patchers:
            patcher.stop()
        self.db.close()
        self.temp.cleanup()

    def make_root(self):
        try:
            self.root = ctk.CTk()
        except tkinter.TclError as error:
            self.skipTest(f"No display available: {error}")
        return self.root

    def make_app(self, authenticate=True):
        try:
            self.app = main_module.FocusVisionApp()
        except tkinter.TclError as error:
            self.skipTest(f"No display available: {error}")
        self.app.update()
        if authenticate:
            self.app.on_login_success(self.user_id, "Siddik")
            end = time.time() + 0.15
            while time.time() < end:
                self.app.update()
                time.sleep(0.01)
        return self.app

    def snapshot(self):
        cursor = self.db.connection.cursor()
        users = cursor.execute("SELECT * FROM users ORDER BY id").fetchall()
        sessions = cursor.execute("SELECT * FROM sessions ORDER BY id").fetchall()
        usage = cursor.execute("SELECT * FROM app_usage ORDER BY id").fetchall()
        return users, sessions, usage

    def photo(self):
        path = Path(self.temp.name) / "face.jpg"
        Image.new("RGB", (64, 64), "gray").save(path)
        return str(path)


class MainWindowTests(GuiTestCase):
    def test_window_size_and_sidebar_pages(self):
        app = self.make_app()
        self.assertTrue(app.geometry().startswith("1100x700"), app.geometry())
        self.assertEqual(tuple(app.wm_minsize()), (900, 600))
        buttons = [
            str(child.cget("text")) for child in app.sidebar.winfo_children()
            if isinstance(child, ctk.CTkButton)
        ]
        self.assertEqual(buttons[:8], [
            "Dashboard", "Registration", "Face Verification", "Smart App Blocker",
            "Procrastination Tracker", "Reports", "Settings", "Productivity Session"
        ])
        self.assertEqual(buttons[8], "Sign Out")


    def test_fresh_install_requires_registration_before_sign_in(self):
        self.db.connection.execute("DELETE FROM app_usage")
        self.db.connection.execute("DELETE FROM sessions")
        self.db.connection.execute("DELETE FROM users")
        self.db.connection.commit()

        app = self.make_app(authenticate=False)
        self.assertEqual(app.current_page, "Registration")
        self.assertEqual(str(app.menu_buttons["Dashboard"].cget("state")), "disabled")
        app.show_page("Dashboard")
        self.assertEqual(app.current_page, "Registration")
        self.assertIsNone(app.session_page)

    def test_unverified_user_cannot_open_protected_pages(self):
        app = self.make_app(authenticate=False)
        self.assertIsNone(app.authenticated_user_id)
        self.assertEqual(app.current_page, "Face Verification")
        self.assertEqual(str(app.menu_buttons["Productivity Session"].cget("state")), "disabled")
        app.show_page("Productivity Session")
        self.assertEqual(app.current_page, "Face Verification")
        self.assertIsNone(app.session_page)
        self.assertEqual(len(self.db.get_sessions()), 1)

    def test_successful_login_unlocks_pages_and_logout_locks_them_again(self):
        app = self.make_app(authenticate=False)
        app.on_login_success(self.user_id, "Siddik")
        end = time.time() + 0.15
        while time.time() < end:
            app.update()
            time.sleep(0.01)
        self.assertEqual(app.authenticated_user_id, self.user_id)
        self.assertEqual(str(app.menu_buttons["Productivity Session"].cget("state")), "normal")
        app.sign_out()
        self.assertIsNone(app.authenticated_user_id)
        self.assertEqual(app.current_page, "Face Verification")
        self.assertEqual(str(app.menu_buttons["Productivity Session"].cget("state")), "disabled")

    def test_every_page_opens_without_error(self):
        app = self.make_app()
        for name in ["Registration", "Face Verification", "Smart App Blocker",
                     "Procrastination Tracker", "Reports", "Settings",
                     "Productivity Session", "Dashboard"]:
            app.show_page(name)
            app.update()
            self.assertEqual(app.current_page, name)

    def test_reports_use_the_user_facing_labels(self):
        measured = self.db.start_session(self.user_id)
        self.db.save_app_usage(measured, {"Code": 75})
        self.db.end_session(measured, 300, 60, True)
        self.db.connection.execute("UPDATE sessions SET duration_seconds = 400 WHERE id = ?", (measured,))
        self.db.connection.commit()

        root = self.make_root()
        page = gui.reports_page.ReportsPage(root, user_id=self.user_id)
        page.pack(fill="both", expand=True)
        root.update()
        text = "\n".join(label_texts(page))

        self.assertIn("Total Session Time: 00:06:40", text)
        self.assertIn("Active Time: 00:05:00", text)
        self.assertIn("Idle Time: 00:01:00", text)
        self.assertIn("Active Time: Not measured", text)
        self.assertIn("Application Usage", text)
        self.assertIn("Code: 00:01:15", text)
        for forbidden in ("Keyboard/Mouse", "Face Presence", "Focus Time", "Away Time"):
            self.assertNotIn(forbidden, text)


class SessionTests(GuiTestCase):
    def run_session(self, app):
        source = FakeSource()
        tracker = FakeTracker()

        def make_monitor(on_state_change=None):
            return RealActivityMonitor(
                source=source, idle_threshold=60, interval=0.05, on_state_change=on_state_change
            )

        def fake_start_tracking(page):
            page.app_tracker = tracker
            return True

        patches = [
            mock.patch.object(gui.session_page, "ActivityMonitor", make_monitor),
            mock.patch.object(gui.session_page.SessionPage, "start_app_tracking", fake_start_tracking),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        app.show_page("Productivity Session")
        page = app.session_page
        page.start_session()
        return page, source, tracker

    def pump(self, app, seconds):
        end = time.time() + seconds
        while time.time() < end:
            app.update()
            time.sleep(0.02)

    def test_session_keeps_running_while_navigating_and_stops_once(self):
        app = self.make_app()
        page, source, tracker = self.run_session(app)
        session_id = page.session_id
        self.assertIsNotNone(session_id)

        self.pump(app, 1.3)
        for name in ["Dashboard", "Reports", "Smart App Blocker", "Procrastination Tracker"]:
            app.show_page(name)
            self.pump(app, 0.1)
            self.assertEqual(page.session_id, session_id)

        source.idle = 120
        self.pump(app, 1.3)
        self.assertNotIn("pause", tracker.calls)
        self.assertNotIn("resume", tracker.calls)
        self.assertEqual(page.activity_monitor.get_totals()["state"], "idle")

        app.show_page("Productivity Session")
        self.assertTrue(page.stop_session())
        self.assertFalse(page.stop_session())

        cursor = self.db.connection.cursor()
        rows = cursor.execute(
            "SELECT end_time, focus_seconds, away_seconds, presence_tracking_enabled "
            "FROM sessions WHERE id = ?", (session_id,)
        ).fetchall()
        self.assertEqual(len(rows), 1)
        end_time, active, idle, measured = rows[0]
        self.assertIsNotNone(end_time)
        self.assertGreaterEqual(active, 1)
        self.assertGreaterEqual(idle, 1)
        self.assertEqual(measured, 1)
        self.assertEqual(tracker.calls.count("stop"), 1)
        self.assertEqual(dict(self.db.get_app_usage(session_id)), {"Firefox": 12})
        self.assertEqual(len(self.db.get_sessions()), 2)

    def test_closing_the_window_saves_a_running_session(self):
        app = self.make_app()
        page, _source, _tracker = self.run_session(app)
        session_id = page.session_id
        self.pump(app, 0.3)
        app.on_close()
        self.app = None
        end_time = self.db.connection.execute(
            "SELECT end_time FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()[0]
        self.assertIsNotNone(end_time)

    def test_session_still_saves_when_activity_detection_is_unavailable(self):
        app = self.make_app()

        class Broken:
            def __init__(self, **kwargs):
                raise RuntimeError("no idle API here")

        with mock.patch.object(gui.session_page, "ActivityMonitor", Broken), \
             mock.patch.object(gui.session_page.SessionPage, "start_app_tracking", lambda page: False):
            app.show_page("Productivity Session")
            page = app.session_page
            page.start_session()
            session_id = page.session_id
            self.assertIsNotNone(session_id)
            self.assertTrue(page.stop_session())

        row = self.db.connection.execute(
            "SELECT end_time, presence_tracking_enabled FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        self.assertIsNotNone(row[0])
        self.assertEqual(row[1], 0)

    def test_user_list_refreshes_after_profile_changes(self):
        app = self.make_app()
        app.show_page("Productivity Session")
        page = app.session_page
        self.assertIn("Siddik (ID: 1)", page.user_map)
        self.assertEqual(set(page.user_map.values()), {self.user_id})
        self.db.update_user_profile(self.user_id, "Md. Siddik", FACE_B, b"x")
        new_id = self.db.register_user_if_unique("Second", FACE_C, b"y")["user_id"]
        app.show_page("Dashboard")
        app.show_page("Productivity Session")
        self.assertIn("Md. Siddik (ID: 1)", page.user_map)
        self.assertNotIn(f"Second (ID: {new_id})", page.user_map)
        self.assertEqual(page.authenticated_user_id, self.user_id)


class RegistrationTests(GuiTestCase):
    def make_page(self, embedding, authenticated_user_id=None):
        root = self.make_root()
        if authenticated_user_id is None:
            authenticated_user_id = self.user_id
        page = gui.register_page.RegisterPage(root, authenticated_user_id=authenticated_user_id)
        page.pack(fill="both", expand=True)
        page.face_engine = FakeFaceEngine(embedding)
        page.image_path = self.photo()
        page.password_entry.insert(0, "test-pass-123")
        page.confirm_password_entry.insert(0, "test-pass-123")
        root.update()
        askyesno = mock.patch.object(gui.register_page.messagebox, "askyesno", return_value=True)
        askyesno.start()
        self.addCleanup(askyesno.stop)
        return page


    def test_update_profile_is_disabled_until_sign_in(self):
        root = self.make_root()
        page = gui.register_page.RegisterPage(root)
        page.pack(fill="both", expand=True)
        page.image_path = self.photo()
        page.name_entry.insert(0, "Siddik")
        self.assertEqual(str(page.update_button.cget("state")), "disabled")
        page.register_user("update")
        self.assertIn("Sign in with your registered face", page.status_label.cget("text"))
        self.assertEqual(len(self.db.get_users()), 1)

    def test_dropdown_shows_name_and_permanent_id_and_fills_the_name(self):
        page = self.make_page(FACE_B)
        self.assertEqual(page.account_options, {"Siddik (ID: 1)": 1})
        page._on_account_selected("Siddik (ID: 1)")
        self.assertEqual(page.name_entry.get(), "Siddik")
        self.assertEqual(page.selected_account_id, 1)

    def test_update_uses_the_selected_id_even_for_a_very_different_photo(self):
        before_users, before_sessions, before_usage = self.snapshot()
        page = self.make_page(FACE_B)
        page._on_account_selected("Siddik (ID: 1)")
        page.name_entry.delete(0, "end")
        page.name_entry.insert(0, "Md. Siddik")

        with mock.patch.object(page.db, "register_user_if_unique") as register_spy:
            page.register_user("update")
            register_spy.assert_not_called()

        self.assertIn("Profile updated successfully. User ID remains 1.", page.status_label.cget("text"))
        users, sessions, usage = self.snapshot()
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0][0], before_users[0][0])
        self.assertEqual(users[0][1], before_users[0][1])
        self.assertEqual(users[0][3], before_users[0][3])
        self.assertEqual(users[0][2], "Md. Siddik")
        self.assertEqual(self.db.get_face_data(1), FACE_B)
        self.assertEqual(sessions, before_sessions)
        self.assertEqual(usage, before_usage)
        self.assertEqual(len(page.face_engine.calls), 1)
        self.assertIn("Md. Siddik (ID: 1)", page.account_options)

    def test_update_without_selecting_an_account_changes_nothing(self):
        before = self.snapshot()
        page = self.make_page(FACE_B)
        page.selected_account_id = None
        page.name_entry.insert(0, "Someone")
        page.register_user("update")
        self.assertIn("Select the existing account", page.status_label.cget("text"))
        self.assertEqual(page.face_engine.calls, [])
        self.assertEqual(self.snapshot(), before)

    def test_update_that_matches_another_account_is_stopped(self):
        second = self.db.register_user_if_unique("Second", FACE_C, b"y")["user_id"]
        before = self.snapshot()
        page = self.make_page(FACE_A, authenticated_user_id=second)
        page._on_account_selected(f"Second (ID: {second})")
        page.register_user("update")
        text = page.status_label.cget("text")
        self.assertIn("Siddik (ID: 1)", text)
        self.assertIn("Nothing was changed", text)
        self.assertEqual(self.snapshot(), before)

    def test_new_registration_saves_password_hash_and_exact_photo_hash(self):
        page = self.make_page(FACE_D)
        page.name_entry.insert(0, "New Student")
        selected_photo = page.image_path
        expected_photo_hash = self.db.hash_photo_file(selected_photo)
        page.register_user("register")

        user_id = 2
        row = self.db.connection.execute(
            "SELECT password_hash, photo_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertNotIn("test-pass-123", row[0])
        self.assertEqual(row[1], expected_photo_hash)
        self.assertEqual(
            self.db.verify_user_credentials(user_id, "test-pass-123", expected_photo_hash)["status"],
            "authenticated",
        )

    def test_register_same_face_creates_no_duplicate(self):
        before = self.snapshot()
        page = self.make_page(FACE_A)
        page.name_entry.insert(0, "Another Name")
        page.register_user("register")
        self.assertIn("already registered as Siddik (ID: 1)", page.status_label.cget("text"))
        self.assertIn("No new account was created", page.status_label.cget("text"))
        self.assertEqual(self.snapshot(), before)

    def test_register_new_face_creates_a_new_account(self):
        page = self.make_page(FACE_D)
        page.name_entry.insert(0, "New Student")
        page.register_user("register")
        self.assertIn("Account created successfully. User ID: 2", page.status_label.cget("text"))
        self.assertEqual(len(self.db.get_users()), 2)
        self.assertEqual(self.db.get_face_data(1), FACE_A)

    def test_failed_face_detection_leaves_the_database_unchanged(self):
        before = self.snapshot()
        page = self.make_page(None)
        page.name_entry.insert(0, "Siddik")
        page.register_user("register")
        self.assertIn("No face was detected", page.status_label.cget("text"))
        self.assertEqual(self.snapshot(), before)

        page._on_account_selected("Siddik (ID: 1)")
        page.register_user("update")
        self.assertIn("No face was detected", page.status_label.cget("text"))
        self.assertEqual(self.snapshot(), before)

    def test_temporary_camera_photo_is_deleted(self):
        page = self.make_page(FACE_D)
        handle, path = tempfile.mkstemp(suffix=".jpg")
        os.close(handle)
        Image.new("RGB", (32, 32), "white").save(path)
        page._on_photo_captured(path)
        self.assertTrue(os.path.exists(path))
        page.clear_form()
        self.assertFalse(os.path.exists(path))

    def test_camera_starts_only_when_asked_and_is_released_on_close(self):
        fake_camera = mock.MagicMock()
        fake_camera.isOpened.return_value = True
        fake_camera.read.return_value = (True, np.zeros((120, 160, 3), dtype=np.uint8))

        with mock.patch("cv2.VideoCapture", return_value=fake_camera) as capture:
            page = self.make_page(FACE_D)
            page.open_camera_window()
            window = page.camera_window
            window.age_gender_failed = True
            self.root.update()
            capture.assert_not_called()

            window.start_camera()
            self.root.update()
            capture.assert_called_once()
            window.close_window()
            fake_camera.release.assert_called()
            self.assertIsNone(window.camera)

    def test_camera_that_cannot_open_shows_a_message_and_upload_still_works(self):
        fake_camera = mock.MagicMock()
        fake_camera.isOpened.return_value = False
        with mock.patch("cv2.VideoCapture", return_value=fake_camera):
            page = self.make_page(FACE_D)
            page.open_camera_window()
            window = page.camera_window
            window.start_camera()
            self.assertIn("could not be opened", window.info_label.cget("text"))
            fake_camera.release.assert_called()
            window.close_window()
        self.assertTrue(page.image_path)


class VerificationTests(GuiTestCase):
    def test_exact_photo_and_password_authenticate_without_embedding_match(self):
        photo = self.photo()
        photo_hash = self.db.hash_photo_file(photo)
        password_hash = self.db.hash_password("secure-pin-123")
        created = self.db.register_user_if_unique(
            "Secure User", FACE_B, b"preview",
            password_hash=password_hash,
            photo_hash=photo_hash,
        )
        root = self.make_root()
        callback = mock.Mock(return_value=True)
        page = gui.verify_page.VerifyPage(root, on_authenticated=callback)
        page.pack(fill="both", expand=True)
        engine = FakeFaceEngine(None)
        page.face_engine = engine
        page.image_path = photo
        page.password_entry.insert(0, "secure-pin-123")
        page.user_select.set(f"Secure User (ID: {created['user_id']})")
        page.verify_user()

        callback.assert_called_once_with(created["user_id"], "Secure User")
        self.assertEqual(engine.calls, [])

    def test_different_photo_of_same_user_is_rejected_even_with_correct_password(self):
        registered_photo = self.photo()
        photo_hash = self.db.hash_photo_file(registered_photo)
        password_hash = self.db.hash_password("secure-pin-123")
        created = self.db.register_user_if_unique(
            "Secure User", FACE_B, b"preview",
            password_hash=password_hash,
            photo_hash=photo_hash,
        )
        different_photo = Path(self.temp.name) / "different-photo.jpg"
        different_photo.write_bytes(Path(registered_photo).read_bytes() + b"different-bytes")

        root = self.make_root()
        callback = mock.Mock()
        page = gui.verify_page.VerifyPage(root, on_authenticated=callback)
        page.pack(fill="both", expand=True)
        engine = FakeFaceEngine(FACE_B)
        engine.verify_result = True
        page.face_engine = engine
        page.image_path = str(different_photo)
        page.password_entry.insert(0, "secure-pin-123")
        page.user_select.set(f"Secure User (ID: {created['user_id']})")
        page.verify_user()

        callback.assert_not_called()
        self.assertEqual(engine.calls, [])
        self.assertIn("exact original photo file did not match", page.status_label.cget("text"))

    def test_no_face_in_photo_is_reported_clearly(self):
        root = self.make_root()
        page = gui.verify_page.VerifyPage(root)
        page.pack(fill="both", expand=True)
        page.face_engine = FakeFaceEngine(None)
        page.image_path = self.photo()
        page.password_entry.insert(0, "legacy-pass-123")
        page.user_select.set("Siddik (ID: 1)")
        with mock.patch.object(gui.verify_page.messagebox, "askyesno", return_value=True):
            page.verify_user()
        self.assertIn("No face was detected", page.status_label.cget("text"))

    def test_successful_face_verification_calls_login_callback(self):
        root = self.make_root()
        callback = mock.Mock()
        page = gui.verify_page.VerifyPage(root, on_authenticated=callback)
        page.pack(fill="both", expand=True)
        engine = FakeFaceEngine(FACE_A)
        engine.verify_result = True
        page.face_engine = engine
        page.image_path = self.photo()
        page.password_entry.insert(0, "legacy-pass-123")
        page.user_select.set("Siddik (ID: 1)")
        with mock.patch.object(gui.verify_page.messagebox, "askyesno", return_value=True):
            page.verify_user()
        callback.assert_called_once_with(self.user_id, "Siddik")
        self.assertIn("Legacy account secured", page.status_label.cget("text"))

    def test_failed_face_verification_does_not_authenticate(self):
        root = self.make_root()
        callback = mock.Mock()
        page = gui.verify_page.VerifyPage(root, on_authenticated=callback)
        page.pack(fill="both", expand=True)
        engine = FakeFaceEngine(FACE_A)
        engine.verify_result = False
        page.face_engine = engine
        page.image_path = self.photo()
        page.password_entry.insert(0, "legacy-pass-123")
        page.user_select.set("Siddik (ID: 1)")
        with mock.patch.object(gui.verify_page.messagebox, "askyesno", return_value=True):
            page.verify_user()
        callback.assert_not_called()
        self.assertIn("Access denied", page.status_label.cget("text"))


if __name__ == "__main__":
    unittest.main()

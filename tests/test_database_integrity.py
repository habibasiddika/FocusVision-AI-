import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from database.db_manager import DatabaseManager


class DatabaseIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test.db"
        self.db = DatabaseManager(database_path=self.database_path)

    def tearDown(self):
        self.db.close()
        self.temp_dir.cleanup()

    def test_same_face_does_not_create_second_account(self):
        first = self.db.register_user_if_unique(
            "A User",
            [1.0, 0.0, 0.0],
            b"first-photo"
        )
        duplicate = self.db.register_user_if_unique(
            "A Different Name",
            [0.999, 0.02, 0.0],
            b"new-photo"
        )

        self.assertEqual(first["status"], "created")
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(first["user_id"], duplicate["user_id"])
        self.assertEqual(len(self.db.get_users()), 1)

    def test_existing_account_name_and_photo_can_be_updated(self):
        created = self.db.register_user_if_unique(
            "Original Name",
            [1.0, 0.0, 0.0],
            b"old-photo"
        )
        result = self.db.update_user_profile(
            created["user_id"],
            "Updated Name",
            [0.999, 0.01, 0.0],
            b"new-photo"
        )
        profile = self.db.get_user_profile(created["user_id"])

        self.assertEqual(result["status"], "updated")
        self.assertEqual(profile[2], "Updated Name")
        self.assertEqual(bytes(profile[4]), b"new-photo")
        self.assertEqual(len(self.db.get_users()), 1)

    def test_different_face_can_create_another_account(self):
        first = self.db.register_user_if_unique("User One", [1.0, 0.0], b"one")
        second = self.db.register_user_if_unique("User Two", [0.0, 1.0], b"two")
        self.assertEqual(first["status"], "created")
        self.assertEqual(second["status"], "created")
        self.assertEqual(len(self.db.get_users()), 2)

    def test_profile_update_cannot_take_another_accounts_identity(self):
        first = self.db.register_user_if_unique("User One", [1.0, 0.0], b"one")
        second = self.db.register_user_if_unique("User Two", [0.0, 1.0], b"two")
        result = self.db.update_user_profile(
            first["user_id"],
            "Changed Name",
            [0.0, 1.0],
            b"wrong-photo"
        )
        self.assertEqual(result["status"], "identity_conflict")
        self.assertEqual(self.db.get_user_profile(first["user_id"])[2], "User One")
        self.assertEqual(len(self.db.get_users()), 2)


    def test_session_history_is_scoped_to_the_requested_user(self):
        first = self.db.register_user_if_unique("User One", [1.0, 0.0], b"one")
        second = self.db.register_user_if_unique("User Two", [0.0, 1.0], b"two")
        first_session = self.db.start_session(first["user_id"])
        self.db.end_session(first_session)
        second_session = self.db.start_session(second["user_id"])
        self.db.end_session(second_session)

        first_rows = self.db.get_sessions_with_tracking(first["user_id"])
        second_rows = self.db.get_sessions_with_tracking(second["user_id"])

        self.assertEqual([row[1] for row in first_rows], [first["user_id"]])
        self.assertEqual([row[1] for row in second_rows], [second["user_id"]])
        self.assertNotEqual(first_rows[0][0], second_rows[0][0])

    def test_unique_account_key_is_saved(self):
        self.db.register_user_if_unique("User One", [1.0, 0.0], b"one")
        self.db.register_user_if_unique("User Two", [0.0, 1.0], b"two")
        rows = self.db.connection.execute(
            "SELECT account_key FROM users ORDER BY id"
        ).fetchall()
        keys = [row[0] for row in rows]
        self.assertTrue(all(keys))
        self.assertEqual(len(keys), len(set(keys)))

    def test_app_usage_is_read_back_for_correct_session(self):
        user = self.db.register_user_if_unique("User One", [1.0, 0.0], b"one")
        session_id = self.db.start_session(user["user_id"])
        self.db.save_app_usage(session_id, {"code": 23, "chrome": 8})
        self.assertEqual(
            dict(self.db.get_app_usage(session_id)),
            {"code": 23, "chrome": 8}
        )


    def test_presence_tracking_flag_is_saved_with_session(self):
        user = self.db.register_user_if_unique("Presence User", [1.0, 0.0], b"photo")
        session_id = self.db.start_session(user["user_id"])
        self.assertTrue(self.db.end_session(
            session_id,
            focus_seconds=15,
            away_seconds=6,
            presence_tracking_enabled=True
        ))
        row = self.db.get_sessions_with_tracking()[0]
        self.assertEqual(row[5], 15)
        self.assertEqual(row[6], 6)
        self.assertEqual(row[7], 1)

    def test_presence_checkpoints_survive_session_recovery(self):
        user = self.db.register_user_if_unique("Checkpoint User", [1.0, 0.0], b"photo")
        session_id = self.db.start_session(user["user_id"])
        self.assertTrue(self.db.update_session_presence(session_id, 42, 12, True))
        self.assertEqual(self.db.recover_abandoned_sessions(), 1)
        row = self.db.get_sessions_with_tracking()[0]
        self.assertIsNotNone(row[3])
        self.assertEqual(row[5], 42)
        self.assertEqual(row[6], 12)
        self.assertEqual(row[7], 1)

    def test_camera_not_used_is_recorded_explicitly(self):
        user = self.db.register_user_if_unique("No Camera User", [0.0, 1.0], b"photo")
        session_id = self.db.start_session(user["user_id"])
        self.assertTrue(self.db.end_session(session_id))
        row = self.db.get_sessions_with_tracking()[0]
        self.assertEqual(row[5], 0)
        self.assertEqual(row[6], 0)
        self.assertEqual(row[7], 0)

    def test_legacy_sessions_get_presence_flag_without_losing_history(self):
        self.db.close()
        self.database_path.unlink(missing_ok=True)
        connection = sqlite3.connect(self.database_path)
        connection.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, face_data TEXT)"
        )
        connection.execute(
            "INSERT INTO users (name, face_data) VALUES (?, ?)",
            ("Legacy User", json.dumps([1.0, 0.0]))
        )
        connection.execute(
            "CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, start_time TEXT NOT NULL, end_time TEXT, duration_seconds INTEGER DEFAULT 0, focus_seconds INTEGER DEFAULT 0, away_seconds INTEGER DEFAULT 0)"
        )
        connection.execute(
            "INSERT INTO sessions (user_id, start_time, end_time, duration_seconds) VALUES (1, '2026-01-01T10:00:00', '2026-01-01T10:10:00', 600)"
        )
        connection.commit()
        connection.close()

        self.db = DatabaseManager(database_path=self.database_path)
        row = self.db.get_sessions_with_tracking()[0]
        self.assertEqual(row[0], 1)
        self.assertEqual(row[4], 600)
        self.assertEqual(row[7], 0)

    def test_legacy_database_is_migrated_without_losing_users(self):
        self.db.close()
        self.database_path.unlink(missing_ok=True)
        connection = sqlite3.connect(self.database_path)
        connection.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, face_data TEXT)"
        )
        connection.execute(
            "INSERT INTO users (name, face_data) VALUES (?, ?)",
            ("Existing User", json.dumps([1.0, 0.0]))
        )
        connection.commit()
        connection.close()

        self.db = DatabaseManager(database_path=self.database_path)
        user = self.db.get_user_profile(1)
        self.assertIsNotNone(user)
        self.assertEqual(user[2], "Existing User")
        self.assertTrue(user[1])


if __name__ == "__main__":
    unittest.main()

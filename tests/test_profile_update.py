import os
import tempfile
import unittest
from pathlib import Path

from database.db_manager import DatabaseManager

OLD_FACE = [1.0, 0.0, 0.0, 0.0]
VERY_DIFFERENT_NEW_FACE = [0.0, 1.0, 0.0, 0.0]
OTHER_PERSON_FACE = [0.0, 0.0, 1.0, 0.0]


class ProfileUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "fresh.db"
        self.db = DatabaseManager(database_path=self.path)

    def tearDown(self):
        self.db.close()
        self.temp_dir.cleanup()

    def _snapshot(self):
        cursor = self.db.connection.cursor()
        cursor.execute("SELECT id, account_key, name, created_at, face_data, profile_image FROM users ORDER BY id")
        users = cursor.fetchall()
        cursor.execute("SELECT * FROM sessions ORDER BY id")
        sessions = cursor.fetchall()
        cursor.execute("SELECT * FROM app_usage ORDER BY id")
        usage = cursor.fetchall()
        return users, sessions, usage

    def test_fresh_database_is_created_automatically(self):
        self.assertTrue(self.path.exists())
        self.assertEqual(self.db.get_users(), [])

    def test_register_creates_account_and_same_face_is_not_duplicated(self):
        first = self.db.register_user_if_unique("Siddik", OLD_FACE, b"photo")
        again = self.db.register_user_if_unique("Someone", OLD_FACE, b"photo2")
        self.assertEqual(first["status"], "created")
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(again["user_id"], first["user_id"])
        self.assertEqual(len(self.db.get_users()), 1)

    def test_update_with_very_different_photo_keeps_id_key_date_and_history(self):
        user_id = self.db.register_user_if_unique("Siddik", OLD_FACE, b"old")["user_id"]
        session_id = self.db.start_session(user_id)
        self.db.save_app_usage(session_id, {"Google Chrome": 36})
        self.db.end_session(session_id, 5, 7, True)

        before_users, before_sessions, before_usage = self._snapshot()

        result = self.db.update_user_profile(
            user_id, "Md. Siddik", VERY_DIFFERENT_NEW_FACE, b"new"
        )
        self.assertEqual(result["status"], "updated")

        after_users, after_sessions, after_usage = self._snapshot()
        self.assertEqual(len(after_users), 1)
        old_row, new_row = before_users[0], after_users[0]
        self.assertEqual(new_row[0], old_row[0])
        self.assertEqual(new_row[1], old_row[1])
        self.assertEqual(new_row[3], old_row[3])
        self.assertEqual(new_row[2], "Md. Siddik")
        self.assertNotEqual(new_row[4], old_row[4])
        self.assertEqual(self.db.get_face_data(user_id), VERY_DIFFERENT_NEW_FACE)
        self.assertEqual(bytes(new_row[5]), b"new")
        self.assertEqual(after_sessions, before_sessions)
        self.assertEqual(after_usage, before_usage)

    def test_update_does_not_use_the_new_photo_to_find_the_account(self):
        first = self.db.register_user_if_unique("One", OLD_FACE, b"1")["user_id"]
        second = self.db.register_user_if_unique("Two", OTHER_PERSON_FACE, b"2")["user_id"]

        result = self.db.update_user_profile(second, "Two", VERY_DIFFERENT_NEW_FACE, b"new")
        self.assertEqual(result, {"status": "updated", "user_id": second})
        self.assertEqual(self.db.get_face_data(first), OLD_FACE)
        self.assertEqual(self.db.get_face_data(second), VERY_DIFFERENT_NEW_FACE)
        self.assertEqual(len(self.db.get_users()), 2)

    def test_identity_conflict_with_another_account_changes_nothing(self):
        first = self.db.register_user_if_unique("One", OLD_FACE, b"1")["user_id"]
        second = self.db.register_user_if_unique("Two", OTHER_PERSON_FACE, b"2")["user_id"]
        before = self._snapshot()

        result = self.db.update_user_profile(second, "Two", OLD_FACE, b"stolen")
        self.assertEqual(result["status"], "identity_conflict")
        self.assertEqual(result["user_id"], first)
        self.assertEqual(self._snapshot(), before)

    def test_updating_with_own_old_face_is_not_a_conflict(self):
        user_id = self.db.register_user_if_unique("One", OLD_FACE, b"1")["user_id"]
        result = self.db.update_user_profile(user_id, "One Renamed", OLD_FACE, b"again")
        self.assertEqual(result["status"], "updated")

    def test_update_of_missing_account_never_creates_one(self):
        self.db.register_user_if_unique("One", OLD_FACE, b"1")
        result = self.db.update_user_profile(999, "Ghost", VERY_DIFFERENT_NEW_FACE, b"x")
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(len(self.db.get_users()), 1)

    def test_invalid_embedding_is_rejected_before_any_change(self):
        user_id = self.db.register_user_if_unique("One", OLD_FACE, b"1")["user_id"]
        before = self._snapshot()
        with self.assertRaises(ValueError):
            self.db.update_user_profile(user_id, "One", None, b"x")
        with self.assertRaises(ValueError):
            self.db.register_user_if_unique("Two", [], b"x")
        self.assertEqual(self._snapshot(), before)


if __name__ == "__main__":
    unittest.main()


SAMPLES = Path(__file__).resolve().parent.parent / "face_detection"


@unittest.skipUnless(
    os.environ.get("FOCUSVISION_FACE_TESTS") == "1",
    "Set FOCUSVISION_FACE_TESTS=1 to run the real FaceNet workflow test."
)
class RealFaceWorkflowTests(unittest.TestCase):

    def test_update_with_a_completely_different_photo_keeps_the_account(self):
        from face_detection.face_verification import FaceVerification
        engine = FaceVerification()
        old_photo = engine.create_embedding(str(SAMPLES / "woman1.jpg"))
        new_photo = engine.create_embedding(str(SAMPLES / "kid1.jpg"))
        self.assertGreater(
            FaceVerification.calculate_distance(old_photo, new_photo), DatabaseManager.FACE_MATCH_THRESHOLD
        )

        with tempfile.TemporaryDirectory() as folder:
            db = DatabaseManager(database_path=Path(folder) / "real.db")
            try:
                created = db.register_user_if_unique("Siddik", old_photo, b"old")
                self.assertEqual(created["status"], "created")
                session_id = db.start_session(created["user_id"])
                db.end_session(session_id)

                again = db.register_user_if_unique("Siddik 2", old_photo, b"old")
                self.assertEqual(again["status"], "duplicate")

                self.assertEqual(
                    db.register_user_if_unique("Probe", new_photo, b"x")["status"], "created"
                )
                db.connection.execute("DELETE FROM users WHERE name = 'Probe'")
                db.connection.commit()

                result = db.update_user_profile(created["user_id"], "Siddik", new_photo, b"new")
                self.assertEqual(result, {"status": "updated", "user_id": created["user_id"]})
                self.assertEqual(len(db.get_users()), 1)
                self.assertEqual(len(db.get_sessions()), 1)
                self.assertEqual(db.get_face_data(created["user_id"]), new_photo)
            finally:
                db.close()

import hashlib
import tempfile
import unittest
from pathlib import Path

from database.db_manager import DatabaseManager


class PasswordAndExactPhotoAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = DatabaseManager(database_path=self.root / "auth.db")
        self.photo = self.root / "registered-photo.jpg"
        self.photo.write_bytes(b"the exact registered image bytes")
        self.photo_hash = self.db.hash_photo_file(self.photo)
        self.password = "secure-pin-123"
        self.password_hash = self.db.hash_password(self.password)
        result = self.db.register_user_if_unique(
            "Siddik",
            [1.0, 0.0, 0.0],
            b"normalized-profile-preview",
            password_hash=self.password_hash,
            photo_hash=self.photo_hash,
        )
        self.user_id = result["user_id"]

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_exact_photo_and_correct_password_are_both_required(self):
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, self.photo_hash)["status"],
            "authenticated",
        )
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, "wrong-pin-123", self.photo_hash)["status"],
            "denied",
        )
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, hashlib.sha256(b"similar photo").hexdigest())["status"],
            "denied",
        )

    def test_byte_identical_copy_of_exact_photo_is_accepted(self):
        copy = self.root / "copied-photo.jpg"
        copy.write_bytes(self.photo.read_bytes())
        copied_hash = self.db.hash_photo_file(copy)
        self.assertEqual(copied_hash, self.photo_hash)
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, copied_hash)["status"],
            "authenticated",
        )

    def test_reencoded_or_modified_photo_is_rejected(self):
        modified = self.root / "modified-photo.jpg"
        modified.write_bytes(self.photo.read_bytes() + b" ")
        modified_hash = self.db.hash_photo_file(modified)
        self.assertNotEqual(modified_hash, self.photo_hash)
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, modified_hash)["status"],
            "denied",
        )

    def test_password_is_salted_and_plaintext_is_not_stored(self):
        second_hash = self.db.hash_password(self.password)
        self.assertNotEqual(second_hash, self.password_hash)
        stored = self.db.connection.execute(
            "SELECT password_hash FROM users WHERE id = ?", (self.user_id,)
        ).fetchone()[0]
        self.assertNotIn(self.password, stored)
        self.assertTrue(self.db.verify_password(self.password, stored))

    def test_profile_update_changes_photo_hash_but_keeps_password_by_default(self):
        new_photo = self.root / "new-photo.png"
        new_photo.write_bytes(b"new exact original photo bytes")
        new_hash = self.db.hash_photo_file(new_photo)
        before = self.db.connection.execute(
            "SELECT account_key, created_at, password_hash FROM users WHERE id = ?",
            (self.user_id,),
        ).fetchone()

        result = self.db.update_user_profile(
            self.user_id,
            "Siddik Updated",
            [0.0, 1.0, 0.0],
            b"new-preview",
            photo_hash=new_hash,
        )
        after = self.db.connection.execute(
            "SELECT account_key, created_at, password_hash, photo_hash FROM users WHERE id = ?",
            (self.user_id,),
        ).fetchone()

        self.assertEqual(result["status"], "updated")
        self.assertEqual(before, after[:3])
        self.assertEqual(after[3], new_hash)
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, new_hash)["status"],
            "authenticated",
        )
        self.assertEqual(
            self.db.verify_user_credentials(self.user_id, self.password, self.photo_hash)["status"],
            "denied",
        )

    def test_legacy_account_must_be_upgraded_once(self):
        legacy = self.db.register_user_if_unique("Legacy", [0.0, 0.0, 1.0], b"old")
        user_id = legacy["user_id"]
        self.assertEqual(
            self.db.verify_user_credentials(user_id, "legacy-pin", self.photo_hash)["status"],
            "legacy_setup_required",
        )
        self.assertEqual(
            self.db.set_legacy_credentials(user_id, "legacy-pin", self.photo_hash)["status"],
            "configured",
        )
        self.assertEqual(
            self.db.set_legacy_credentials(user_id, "another-pin", self.photo_hash)["status"],
            "already_configured",
        )
        self.assertEqual(
            self.db.verify_user_credentials(user_id, "legacy-pin", self.photo_hash)["status"],
            "authenticated",
        )

    def test_old_database_migration_adds_auth_columns_without_losing_ids_or_sessions(self):
        old_path = self.root / "old.db"
        import sqlite3
        connection = sqlite3.connect(old_path)
        connection.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                face_data TEXT,
                profile_image BLOB
            )
        """)
        connection.execute(
            "INSERT INTO users (account_key, name, face_data) VALUES (?, ?, ?)",
            ("existing-key", "Old User", "[1.0, 0.0]"),
        )
        connection.commit()
        connection.close()

        migrated = DatabaseManager(database_path=old_path)
        try:
            row = migrated.connection.execute(
                "SELECT id, account_key, name, password_hash, photo_hash FROM users"
            ).fetchone()
            self.assertEqual(row[:3], (1, "existing-key", "Old User"))
            self.assertIsNone(row[3])
            self.assertIsNone(row[4])
        finally:
            migrated.close()


if __name__ == "__main__":
    unittest.main()

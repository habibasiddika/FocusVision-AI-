import hashlib
import hmac
import json
import math
import secrets
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path


class DatabaseManager:
    FACE_MATCH_THRESHOLD = 0.40

    def __init__(self, database_path=None):
        project_path = Path(__file__).resolve().parent.parent
        database_folder = project_path / "database"
        database_folder.mkdir(parents=True, exist_ok=True)
        self.database_path = Path(database_path) if database_path else database_folder / "focusvision.db"
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

        self.connection = sqlite3.connect(self.database_path, timeout=15)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA busy_timeout = 15000")
        self._closed = False
        self.create_tables()

    @staticmethod
    def cosine_distance(embedding_a, embedding_b):
        try:
            first = [float(value) for value in embedding_a]
            second = [float(value) for value in embedding_b]
        except (TypeError, ValueError):
            return math.inf

        if not first or len(first) != len(second):
            return math.inf

        dot_product = sum(a * b for a, b in zip(first, second))
        norm_first = math.sqrt(sum(value * value for value in first))
        norm_second = math.sqrt(sum(value * value for value in second))
        if norm_first == 0 or norm_second == 0:
            return math.inf

        similarity = dot_product / (norm_first * norm_second)
        similarity = max(-1.0, min(1.0, similarity))
        return 1.0 - similarity

    def create_tables(self):
        cursor = self.connection.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                face_data TEXT,
                profile_image BLOB,
                password_hash TEXT,
                photo_hash TEXT
            )
        """)

        cursor.execute("PRAGMA table_info(users)")
        user_columns = [column[1] for column in cursor.fetchall()]

        if "face_data" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN face_data TEXT")
        if "account_key" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN account_key TEXT")
        if "profile_image" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN profile_image BLOB")
        if "password_hash" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "photo_hash" not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN photo_hash TEXT")

        cursor.execute("SELECT id FROM users WHERE account_key IS NULL OR account_key = ''")
        for (user_id,) in cursor.fetchall():
            cursor.execute(
                "UPDATE users SET account_key = ? WHERE id = ?",
                (uuid.uuid4().hex, user_id)
            )
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_users_account_key
            ON users(account_key)
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT,
                duration_seconds INTEGER DEFAULT 0,
                focus_seconds INTEGER NOT NULL DEFAULT 0,
                away_seconds INTEGER NOT NULL DEFAULT 0,
                presence_tracking_enabled INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        cursor.execute("PRAGMA table_info(sessions)")
        session_columns = [column[1] for column in cursor.fetchall()]
        if "focus_seconds" not in session_columns:
            cursor.execute(
                "ALTER TABLE sessions ADD COLUMN focus_seconds INTEGER NOT NULL DEFAULT 0"
            )
        if "away_seconds" not in session_columns:
            cursor.execute(
                "ALTER TABLE sessions ADD COLUMN away_seconds INTEGER NOT NULL DEFAULT 0"
            )
        if "presence_tracking_enabled" not in session_columns:
            cursor.execute(
                "ALTER TABLE sessions ADD COLUMN presence_tracking_enabled INTEGER NOT NULL DEFAULT 0"
            )

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS app_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                app_name TEXT NOT NULL,
                duration_seconds INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                UNIQUE(session_id, app_name)
            )
        """)

        self.connection.commit()

    PASSWORD_ITERATIONS = 600_000
    MIN_PASSWORD_LENGTH = 6

    @classmethod
    def hash_password(cls, password):
        if not isinstance(password, str) or len(password) < cls.MIN_PASSWORD_LENGTH:
            raise ValueError(f"Password/PIN must contain at least {cls.MIN_PASSWORD_LENGTH} characters.")
        if len(password) > 256:
            raise ValueError("Password/PIN is too long.")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, cls.PASSWORD_ITERATIONS
        )
        return (
            f"pbkdf2_sha256${cls.PASSWORD_ITERATIONS}$"
            f"{salt.hex()}${digest.hex()}"
        )

    @staticmethod
    def verify_password(password, encoded_hash):
        if not isinstance(password, str) or not isinstance(encoded_hash, str):
            return False
        try:
            algorithm, iterations_text, salt_text, digest_text = encoded_hash.split("$")
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(iterations_text)
            if iterations < 100_000 or iterations > 2_000_000:
                return False
            salt = bytes.fromhex(salt_text)
            expected = bytes.fromhex(digest_text)
            actual = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), salt, iterations
            )
            return hmac.compare_digest(actual, expected)
        except (ValueError, TypeError):
            return False

    @staticmethod
    def hash_photo_file(image_path):
        path = Path(image_path)
        if not path.is_file():
            raise ValueError("The selected photo file is no longer available.")
        digest = hashlib.sha256()
        with path.open("rb") as photo_file:
            for chunk in iter(lambda: photo_file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def verify_user_credentials(self, user_id, password, photo_hash):
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT password_hash, photo_hash FROM users WHERE id = ?",
            (user_id,)
        )
        row = cursor.fetchone()
        if row is None:
            return {"status": "not_found"}
        password_hash, saved_photo_hash = row
        if password_hash is None and saved_photo_hash is None:
            return {"status": "legacy_setup_required"}
        if not password_hash or not saved_photo_hash:
            return {"status": "incomplete_credentials"}

        password_ok = self.verify_password(password, password_hash)
        photo_ok = (
            isinstance(photo_hash, str)
            and hmac.compare_digest(photo_hash, saved_photo_hash)
        )
        if password_ok and photo_ok:
            return {"status": "authenticated"}
        return {"status": "denied"}

    def set_legacy_credentials(self, user_id, password, photo_hash):
        password_hash = self.hash_password(password)
        if not isinstance(photo_hash, str) or len(photo_hash) != 64:
            raise ValueError("A valid exact-photo SHA-256 hash is required.")

        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "SELECT password_hash, photo_hash FROM users WHERE id = ?",
                (user_id,)
            )
            row = cursor.fetchone()
            if row is None:
                self.connection.rollback()
                return {"status": "not_found"}
            if row[0] is not None or row[1] is not None:
                self.connection.rollback()
                return {"status": "already_configured"}
            cursor.execute("""
                UPDATE users
                SET password_hash = ?, photo_hash = ?
                WHERE id = ? AND password_hash IS NULL AND photo_hash IS NULL
            """, (password_hash, photo_hash, user_id))
            if cursor.rowcount != 1:
                self.connection.rollback()
                return {"status": "already_configured"}
            self.connection.commit()
            return {"status": "configured", "user_id": user_id}
        except Exception:
            self.connection.rollback()
            raise

    def reset_password_with_photo(self, user_id, new_password, photo_hash):
        password_hash = self.hash_password(new_password)
        if not isinstance(photo_hash, str) or len(photo_hash) != 64:
            raise ValueError("A valid exact-photo SHA-256 hash is required.")

        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "SELECT photo_hash FROM users WHERE id = ?",
                (user_id,)
            )
            row = cursor.fetchone()
            if row is None:
                self.connection.rollback()
                return {"status": "not_found"}

            saved_photo_hash = row[0]
            if not saved_photo_hash:
                self.connection.rollback()
                return {"status": "recovery_not_configured"}

            if not hmac.compare_digest(photo_hash, saved_photo_hash):
                self.connection.rollback()
                return {"status": "photo_mismatch"}

            cursor.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (password_hash, user_id)
            )
            if cursor.rowcount != 1:
                self.connection.rollback()
                return {"status": "not_found"}

            self.connection.commit()
            return {"status": "reset"}
        except Exception:
            self.connection.rollback()
            raise

    def recover_abandoned_sessions(self):
        cursor = self.connection.cursor()
        end_time = datetime.now()
        end_text = end_time.isoformat(timespec="seconds")
        recovered_count = 0

        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("""
                SELECT id, start_time
                FROM sessions
                WHERE end_time IS NULL
                ORDER BY id
            """)
            abandoned = cursor.fetchall()

            for session_id, start_text in abandoned:
                try:
                    start_time = datetime.fromisoformat(start_text)
                    duration = max(0, int((end_time - start_time).total_seconds()))
                except (TypeError, ValueError, OverflowError):
                    duration = 0

                cursor.execute("""
                    UPDATE sessions
                    SET end_time = ?, duration_seconds = ?
                    WHERE id = ? AND end_time IS NULL
                """, (end_text, duration, session_id))
                recovered_count += cursor.rowcount

            self.connection.commit()
            return recovered_count
        except Exception:
            self.connection.rollback()
            raise

    def _find_matching_user_in_transaction(self, cursor, embedding, exclude_user_id=None):
        query = "SELECT id, name, face_data FROM users WHERE face_data IS NOT NULL"
        parameters = ()
        if exclude_user_id is not None:
            query += " AND id != ?"
            parameters = (exclude_user_id,)

        cursor.execute(query, parameters)
        best_match = None
        best_distance = math.inf

        for user_id, name, face_text in cursor.fetchall():
            try:
                saved_embedding = json.loads(face_text)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue

            distance = self.cosine_distance(embedding, saved_embedding)
            if distance < best_distance:
                best_distance = distance
                best_match = (user_id, name, distance)

        if best_match and best_match[2] <= self.FACE_MATCH_THRESHOLD:
            return best_match
        return None

    def register_user_if_unique(
        self, name, embedding, profile_image=None, password_hash=None, photo_hash=None
    ):
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Name is required.")
        if not isinstance(embedding, (list, tuple)) or not embedding:
            raise ValueError("A valid face embedding is required to create an account.")
        if (password_hash is None) != (photo_hash is None):
            raise ValueError("Both password and exact-photo credentials must be supplied together.")
        if password_hash is not None and (not isinstance(photo_hash, str) or len(photo_hash) != 64):
            raise ValueError("A valid exact-photo SHA-256 hash is required.")

        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            match = self._find_matching_user_in_transaction(cursor, embedding)
            if match:
                self.connection.commit()
                return {
                    "status": "duplicate",
                    "user_id": match[0],
                    "name": match[1],
                    "distance": match[2]
                }

            account_key = uuid.uuid4().hex
            cursor.execute("""
                INSERT INTO users (
                    account_key, name, face_data, profile_image, password_hash, photo_hash
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                account_key,
                clean_name,
                json.dumps([float(value) for value in embedding]),
                sqlite3.Binary(profile_image) if profile_image else None,
                password_hash,
                photo_hash
            ))
            user_id = cursor.lastrowid
            self.connection.commit()
            return {
                "status": "created",
                "user_id": user_id,
                "account_key": account_key
            }
        except Exception:
            self.connection.rollback()
            raise

    def update_user_profile(
        self, user_id, name, embedding, profile_image=None,
        photo_hash=None, password_hash=None
    ):
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Name is required.")
        if not isinstance(embedding, (list, tuple)) or not embedding:
            raise ValueError("A valid face embedding is required.")

        if photo_hash is not None and (not isinstance(photo_hash, str) or len(photo_hash) != 64):
            raise ValueError("A valid exact-photo SHA-256 hash is required.")

        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
            if cursor.fetchone() is None:
                self.connection.rollback()
                return {"status": "not_found"}

            conflict = self._find_matching_user_in_transaction(
                cursor,
                embedding,
                exclude_user_id=user_id
            )
            if conflict:
                self.connection.rollback()
                return {
                    "status": "identity_conflict",
                    "user_id": conflict[0],
                    "name": conflict[1]
                }

            cursor.execute("""
                UPDATE users
                SET name = ?, face_data = ?, profile_image = ?,
                    photo_hash = COALESCE(?, photo_hash),
                    password_hash = COALESCE(?, password_hash)
                WHERE id = ?
            """, (
                clean_name,
                json.dumps([float(value) for value in embedding]),
                sqlite3.Binary(profile_image) if profile_image else None,
                photo_hash,
                password_hash,
                user_id
            ))
            self.connection.commit()
            return {"status": "updated", "user_id": user_id}
        except Exception:
            self.connection.rollback()
            raise

    def get_user_profile(self, user_id):
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT id, account_key, name, created_at, profile_image
            FROM users
            WHERE id = ?
        """, (user_id,))
        return cursor.fetchone()

    def add_user(self, name, embedding=None, profile_image=None):
        if embedding is None:
            raise ValueError("Face data is required. Use register_user_if_unique().")
        result = self.register_user_if_unique(name, embedding, profile_image)
        return result["user_id"] if result["status"] == "created" else None

    def get_users(self):
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT id, name, created_at
            FROM users
            ORDER BY id
        """)
        return cursor.fetchall()

    def save_face_data(self, user_id, embedding):
        if not isinstance(embedding, (list, tuple)) or not embedding:
            return False

        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
            if cursor.fetchone() is None:
                self.connection.rollback()
                return False

            match = self._find_matching_user_in_transaction(
                cursor,
                embedding,
                exclude_user_id=user_id
            )
            if match:
                self.connection.rollback()
                return False

            cursor.execute("""
                UPDATE users
                SET face_data = ?
                WHERE id = ?
            """, (json.dumps([float(value) for value in embedding]), user_id))
            self.connection.commit()
            return cursor.rowcount > 0
        except Exception:
            self.connection.rollback()
            raise

    def get_user_photo_hash(self, user_id):
        cursor = self.connection.cursor()
        cursor.execute("SELECT photo_hash FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        return row[0] if row else None

    def get_face_data(self, user_id):
        cursor = self.connection.cursor()
        cursor.execute("SELECT face_data FROM users WHERE id = ?", (user_id,))
        result = cursor.fetchone()
        if result is None or result[0] is None:
            return None
        return json.loads(result[0])

    def start_session(self, user_id):
        cursor = self.connection.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
            if cursor.fetchone() is None:
                self.connection.rollback()
                return None

            cursor.execute("""
                SELECT id FROM sessions
                WHERE end_time IS NULL
                ORDER BY id DESC
                LIMIT 1
            """)
            if cursor.fetchone() is not None:
                self.connection.rollback()
                return None

            start_time = datetime.now().isoformat(timespec="seconds")
            cursor.execute("""
                INSERT INTO sessions (user_id, start_time)
                VALUES (?, ?)
            """, (user_id, start_time))
            session_id = cursor.lastrowid
            self.connection.commit()
            return session_id
        except Exception:
            self.connection.rollback()
            raise

    def update_session_presence(self, session_id, focus_seconds, away_seconds, enabled=True):
        cursor = self.connection.cursor()
        cursor.execute("""
            UPDATE sessions
            SET focus_seconds = ?, away_seconds = ?, presence_tracking_enabled = ?
            WHERE id = ? AND end_time IS NULL
        """, (
            max(0, int(focus_seconds or 0)),
            max(0, int(away_seconds or 0)),
            1 if enabled else 0,
            session_id
        ))
        self.connection.commit()
        return cursor.rowcount == 1

    def end_session(
        self,
        session_id,
        focus_seconds=0,
        away_seconds=0,
        presence_tracking_enabled=False
    ):
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT start_time
            FROM sessions
            WHERE id = ? AND end_time IS NULL
        """, (session_id,))
        result = cursor.fetchone()
        if result is None:
            return False

        end_time = datetime.now()
        try:
            start_time = datetime.fromisoformat(result[0])
            duration = max(0, int((end_time - start_time).total_seconds()))
        except (TypeError, ValueError):
            duration = 0

        focus_seconds = max(0, int(focus_seconds or 0))
        away_seconds = max(0, int(away_seconds or 0))

        cursor.execute("""
            UPDATE sessions
            SET end_time = ?, duration_seconds = ?,
                focus_seconds = ?, away_seconds = ?, presence_tracking_enabled = ?
            WHERE id = ? AND end_time IS NULL
        """, (
            end_time.isoformat(timespec="seconds"),
            duration,
            focus_seconds,
            away_seconds,
            1 if presence_tracking_enabled else 0,
            session_id
        ))
        self.connection.commit()
        return cursor.rowcount == 1

    def get_active_session(self, user_id=None):
        cursor = self.connection.cursor()
        if user_id is None:
            cursor.execute("""
                SELECT id, user_id, start_time
                FROM sessions
                WHERE end_time IS NULL
                ORDER BY id DESC
                LIMIT 1
            """)
        else:
            cursor.execute("""
                SELECT id, user_id, start_time
                FROM sessions
                WHERE user_id = ? AND end_time IS NULL
                ORDER BY id DESC
                LIMIT 1
            """, (user_id,))
        return cursor.fetchone()

    def get_sessions(self, user_id=None):
        cursor = self.connection.cursor()
        if user_id is None:
            cursor.execute("""
                SELECT id, user_id, start_time, end_time, duration_seconds
                FROM sessions ORDER BY id DESC
            """)
        else:
            cursor.execute("""
                SELECT id, user_id, start_time, end_time, duration_seconds
                FROM sessions WHERE user_id = ? ORDER BY id DESC
            """, (user_id,))
        return cursor.fetchall()

    def get_sessions_with_tracking(self, user_id=None):
        cursor = self.connection.cursor()
        if user_id is None:
            cursor.execute("""
                SELECT id, user_id, start_time, end_time, duration_seconds,
                       focus_seconds, away_seconds, presence_tracking_enabled
                FROM sessions ORDER BY id DESC
            """)
        else:
            cursor.execute("""
                SELECT id, user_id, start_time, end_time, duration_seconds,
                       focus_seconds, away_seconds, presence_tracking_enabled
                FROM sessions WHERE user_id = ? ORDER BY id DESC
            """, (user_id,))
        return cursor.fetchall()

    def save_app_usage(self, session_id, usage_data):
        cursor = self.connection.cursor()
        for app_name, duration in usage_data.items():
            duration = max(0, int(duration))
            cursor.execute("""
                INSERT INTO app_usage (session_id, app_name, duration_seconds)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id, app_name)
                DO UPDATE SET duration_seconds = excluded.duration_seconds
            """, (session_id, str(app_name), duration))
        self.connection.commit()
        return True

    def get_app_usage(self, session_id):
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT app_name, duration_seconds
            FROM app_usage
            WHERE session_id = ?
            ORDER BY duration_seconds DESC
        """, (session_id,))
        return cursor.fetchall()

    def close(self):
        if not self._closed:
            self.connection.close()
            self._closed = True

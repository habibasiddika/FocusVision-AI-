import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from face_detection import face_verification
    from face_detection.face_verification import FaceVerification
except ModuleNotFoundError as error:
    if error.name == "deepface":
        raise unittest.SkipTest("DeepFace dependency is not installed in this environment.")
    raise

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def fake_result(vector):
    return [{"embedding": list(vector)}]


class FaceVerificationMockedTests(unittest.TestCase):
    def setUp(self):
        handle, self.photo = tempfile.mkstemp(suffix=".jpg")
        os.close(handle)

    def tearDown(self):
        os.remove(self.photo)

    def test_detection_is_always_enforced_and_fallback_detector_is_used(self):
        calls = []

        def represent(**kwargs):
            calls.append(kwargs)
            if kwargs["detector_backend"] == "opencv":
                raise ValueError("Face could not be detected")
            return fake_result([0.1, 0.2, 0.3])

        with mock.patch.object(face_verification.DeepFace, "represent", side_effect=represent):
            engine = FaceVerification()
            embedding = engine.create_embedding(self.photo)

        self.assertEqual(embedding, [0.1, 0.2, 0.3])
        self.assertEqual([c["detector_backend"] for c in calls], ["opencv", "retinaface"])
        self.assertTrue(all(c["enforce_detection"] is True for c in calls))

    def test_no_face_returns_none_with_clear_message(self):
        with mock.patch.object(
            face_verification.DeepFace, "represent", side_effect=ValueError("no face")
        ):
            engine = FaceVerification()
            self.assertIsNone(engine.create_embedding(self.photo))
        self.assertIn("No face was detected", engine.last_error)

    def test_more_than_one_face_is_rejected(self):
        two_faces = fake_result([1, 0]) + fake_result([0, 1])
        with mock.patch.object(face_verification.DeepFace, "represent", return_value=two_faces):
            engine = FaceVerification()
            self.assertIsNone(engine.create_embedding(self.photo))
        self.assertIn("only one face", engine.last_error)

    def test_missing_photo_does_not_call_deepface(self):
        with mock.patch.object(face_verification.DeepFace, "represent") as represent:
            engine = FaceVerification()
            self.assertIsNone(engine.create_embedding("/no/such/photo.jpg"))
            represent.assert_not_called()
        self.assertIn("could not be found", engine.last_error)

    def test_verify_returns_none_when_no_face_and_bool_otherwise(self):
        engine = FaceVerification()
        with mock.patch.object(engine, "create_embedding", return_value=None):
            self.assertIsNone(engine.verify_faces(self.photo, [1.0, 0.0]))
        with mock.patch.object(engine, "create_embedding", return_value=[1.0, 0.0]):
            self.assertTrue(engine.verify_faces(self.photo, [1.0, 0.01]))
            self.assertFalse(engine.verify_faces(self.photo, [0.0, 1.0]))


@unittest.skipUnless(
    os.environ.get("FOCUSVISION_FACE_TESTS") == "1",
    "Set FOCUSVISION_FACE_TESTS=1 to run the real FaceNet test (downloads the model once)."
)
class FaceVerificationRealModelTests(unittest.TestCase):
    SAMPLES = PROJECT_ROOT / "face_detection"

    def test_real_embeddings_and_no_face_photo(self):
        engine = FaceVerification()
        woman = engine.create_embedding(str(self.SAMPLES / "woman1.jpg"))
        kid = engine.create_embedding(str(self.SAMPLES / "kid1.jpg"))
        self.assertEqual(len(woman), 128)
        self.assertEqual(len(kid), 128)
        self.assertLess(engine.calculate_distance(woman, woman), 1e-6)
        self.assertGreater(engine.calculate_distance(woman, kid), engine.MATCH_THRESHOLD)

        self.assertIsNone(engine.create_embedding(str(self.SAMPLES / "minion.jpg")))
        self.assertIn("No face was detected", engine.last_error)

    def test_fallback_detector_finds_faces_the_first_detector_misses(self):
        engine = FaceVerification()
        self.assertIsNotNone(engine.create_embedding(str(self.SAMPLES / "man1.jpg")))


if __name__ == "__main__":
    unittest.main()

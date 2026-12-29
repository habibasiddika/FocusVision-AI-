import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_FILES = [
    path for path in ROOT.rglob("*.py")
    if ".venv" not in path.parts and "__pycache__" not in path.parts
]


def tree_of(relative):
    return ast.parse((ROOT / relative).read_text(encoding="utf-8"))


class ArchitectureTests(unittest.TestCase):
    def test_productivity_session_never_uses_a_camera(self):
        tree = tree_of("gui/session_page.py")
        names = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        } | {
            node.module.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        self.assertNotIn("cv2", names)
        self.assertNotIn("ImageTk", names)
        source = (ROOT / "gui/session_page.py").read_text(encoding="utf-8")
        self.assertNotIn("VideoCapture", source)

    def test_camera_is_opened_only_by_the_manual_start_button_method(self):
        owners = []
        for path in PYTHON_FILES:
            if "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
                for func in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
                    for call in ast.walk(func):
                        if (isinstance(call, ast.Call)
                                and isinstance(call.func, ast.Attribute)
                                and call.func.attr == "VideoCapture"):
                            owners.append((path.name, cls.name, func.name))
            for call in ast.walk(tree):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "VideoCapture"
                        and not any(call is c for o in ast.walk(tree)
                                    if isinstance(o, ast.FunctionDef)
                                    for c in ast.walk(o))):
                    owners.append((path.name, "<module>", "<module>"))
        self.assertTrue(owners)
        self.assertTrue(all(o == ("register_page.py", "CameraCaptureWindow", "start_camera")
                            for o in owners), owners)

    def test_navigation_has_exactly_the_intended_pages(self):
        tree = tree_of("main.py")
        menu = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "menu_items" for t in node.targets
            ):
                menu = [element.value for element in node.value.elts]
        self.assertEqual(menu, [
            "Dashboard", "Registration", "Face Verification", "Smart App Blocker",
            "Procrastination Tracker", "Reports", "Settings", "Productivity Session"
        ])

    def test_no_face_presence_or_face_detection_page_remains(self):
        for removed in ("gui/presence_page.py", "gui/face_page.py",
                        "procrastination_tracker/focus_tracker.py"):
            self.assertFalse((ROOT / removed).exists(), removed)

    def test_grid_propagate_is_never_called_on_a_scrollable_frame(self):
        for path in PYTHON_FILES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            scrollable_names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                    func = node.value.func
                    if isinstance(func, ast.Attribute) and func.attr == "CTkScrollableFrame":
                        for target in node.targets:
                            scrollable_names.add(ast.unparse(target))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "grid_propagate" and node.args):
                    receiver = ast.unparse(node.func.value)
                    self.assertNotIn(receiver, scrollable_names, f"{path.name}: {receiver}")


    def test_authentication_gate_is_required_before_protected_pages(self):
        tree = tree_of("main.py")
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('PUBLIC_PAGES = {"Registration", "Face Verification"}', source)
        self.assertIn('if page_name in self.PROTECTED_PAGES and self.authenticated_user_id is None:', source)
        self.assertIn('button.configure(state="normal" if enabled else "disabled")', source)
        self.assertIn('self.after(100, lambda: self.show_page("Dashboard"))', source)
        self.assertIn('text="Sign Out"', source)

    def test_face_verification_is_the_sign_in_gate(self):
        source = (ROOT / "gui/verify_page.py").read_text(encoding="utf-8")
        self.assertIn("on_authenticated=None", source)
        self.assertIn('credentials["status"] == "authenticated"', source)
        self.assertIn('credentials["status"] == "legacy_setup_required"', source)
        self.assertIn("face_match is not True", source)
        self.assertIn("self.on_authenticated(user_id, user_name)", source)
        self.assertIn("if accepted is False:", source)

    def test_sessions_are_bound_to_the_signed_in_user(self):
        source = (ROOT / "gui/session_page.py").read_text(encoding="utf-8")
        self.assertIn("authenticated_user_id=None", source)
        self.assertIn("user_id = self.authenticated_user_id", source)
        self.assertNotIn("user_id = self.user_map[selected_user]", source)

    def test_personal_pages_filter_data_by_authenticated_user(self):
        for relative in ("gui/dashboard_page.py", "gui/reports_page.py", "gui/procrastination_page.py"):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("self.authenticated_user_id", source) if "procrastination" in relative else self.assertIn("self.user_id", source)
            self.assertIn("get_sessions_with_tracking", source)

    def test_application_usage_is_not_paused_when_keyboard_mouse_idle(self):
        source = (ROOT / "gui/session_page.py").read_text(encoding="utf-8")
        self.assertNotIn("tracker.pause()", source)
        self.assertNotIn("tracker.resume()", source)
        self.assertIn("monitor = ActivityMonitor()", source)

    def test_sign_in_requires_password_and_exact_photo_hash(self):
        verify_source = (ROOT / "gui/verify_page.py").read_text(encoding="utf-8")
        db_source = (ROOT / "database/db_manager.py").read_text(encoding="utf-8")
        self.assertIn("password_entry", verify_source)
        self.assertIn("hash_photo_file", verify_source)
        self.assertIn("verify_user_credentials", verify_source)
        self.assertIn("hashlib.sha256", db_source)
        self.assertIn("pbkdf2_hmac", db_source)
        self.assertIn("self.image_path = None", verify_source)
        self.assertNotIn("self.image_path = str(matches[0])", verify_source)
        self.assertNotIn("folder.glob(", verify_source)

    def test_scripts_and_requirements(self):
        requirements = (ROOT / "requirements.txt").read_text().lower().split()
        names = [line.split(">")[0].split("=")[0].split("<")[0] for line in requirements]
        self.assertIn("opencv-contrib-python-headless", names)
        self.assertNotIn("opencv-python", names)
        self.assertNotIn("opencv-python-headless", names)

        run_sh = (ROOT / "run.sh").read_text()
        run_bat = (ROOT / "run.bat").read_text()
        self.assertTrue(run_sh.startswith("#!/usr/bin/env bash"))
        self.assertIn("main.py", run_sh)
        self.assertIn("main.py", run_bat)


if __name__ == "__main__":
    unittest.main()

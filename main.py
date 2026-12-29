from tkinter import messagebox

import customtkinter as ctk

from app_instance_lock import AppInstanceLock
from database.db_manager import DatabaseManager
from gui.blocker_page import BlockerPage
from gui.dashboard_page import DashboardPage
from gui.procrastination_page import ProcrastinationPage
from gui.register_page import RegisterPage
from gui.reports_page import ReportsPage
from gui.session_page import SessionPage
from gui.settings_page import SettingsPage
from gui.verify_page import VerifyPage


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class FocusVisionApp(ctk.CTk):
    PUBLIC_PAGES = {"Registration", "Face Verification"}
    PROTECTED_PAGES = {
        "Dashboard",
        "Smart App Blocker",
        "Procrastination Tracker",
        "Reports",
        "Settings",
        "Productivity Session",
    }

    def __init__(self):
        super().__init__()

        self.title("FocusVision AI")
        self.geometry("1100x700")
        self.minsize(900, 600)

        self.session_page = None
        self.blocker_page = None
        self.current_page = None
        self._closing = False
        self._shutdown_complete = False
        self.authenticated_user_id = None
        self.authenticated_user_name = None
        self.menu_buttons = {}

        self.recover_previous_sessions()
        has_accounts = self.has_registered_accounts()

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=220, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        ctk.CTkLabel(
            self.sidebar,
            text="FocusVision AI",
            font=("Arial", 23, "bold")
        ).pack(pady=(30, 18))

        self.auth_status_label = ctk.CTkLabel(
            self.sidebar,
            text="Not signed in",
            font=("Arial", 12),
            wraplength=185,
            justify="center"
        )
        self.auth_status_label.pack(fill="x", padx=12, pady=(0, 14))

        menu_items = [
            "Dashboard",
            "Registration",
            "Face Verification",
            "Smart App Blocker",
            "Procrastination Tracker",
            "Reports",
            "Settings",
            "Productivity Session"
        ]

        for item in menu_items:
            button = ctk.CTkButton(
                self.sidebar,
                text=item,
                height=40,
                anchor="w",
                command=lambda name=item: self.show_page(name)
            )
            button.pack(fill="x", padx=15, pady=5)
            self.menu_buttons[item] = button

        self.logout_button = ctk.CTkButton(
            self.sidebar,
            text="Sign Out",
            height=38,
            fg_color="gray40",
            hover_color="gray30",
            command=self.sign_out,
            state="disabled"
        )
        self.logout_button.pack(fill="x", padx=15, pady=(16, 8))

        self.content = ctk.CTkFrame(self, corner_radius=0)
        self.content.grid(
            row=0,
            column=1,
            sticky="nsew",
            padx=20,
            pady=20
        )

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._update_auth_controls()
        self.show_page("Face Verification" if has_accounts else "Registration")

    @staticmethod
    def has_registered_accounts():
        db = DatabaseManager()
        try:
            return bool(db.get_users())
        finally:
            db.close()

    @staticmethod
    def recover_previous_sessions():
        db = DatabaseManager()
        try:
            recovered = db.recover_abandoned_sessions()
            if recovered:
                print(
                    f"Recovered {recovered} unfinished session(s) from the previous run.",
                    flush=True
                )
        except Exception as error:
            print("Session Recovery Error:", error, flush=True)
        finally:
            db.close()

    @staticmethod
    def _exists(widget):
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except Exception:
            return False

    def _update_auth_controls(self):
        signed_in = self.authenticated_user_id is not None
        for page_name, button in self.menu_buttons.items():
            enabled = signed_in or page_name in self.PUBLIC_PAGES
            button.configure(state="normal" if enabled else "disabled")

        self.logout_button.configure(state="normal" if signed_in else "disabled")
        if signed_in:
            self.auth_status_label.configure(
                text=f"Signed in: {self.authenticated_user_name}\nUser ID: {self.authenticated_user_id}",
                text_color="green"
            )
        else:
            self.auth_status_label.configure(
                text="Not signed in\nRegister or verify your face to continue.",
                text_color="orange"
            )

    def on_profile_updated(self, user_id, user_name):
        if self.authenticated_user_id == user_id:
            self.authenticated_user_name = user_name
            self._update_auth_controls()

    def on_account_created(self, user_id, user_name):
        self.auth_status_label.configure(
            text=f"Account created: {user_name} (ID: {user_id})\nPlease sign in.",
            text_color="green"
        )
        self.after(150, lambda: self.show_page("Face Verification"))

    def on_login_success(self, user_id, user_name):
        db = DatabaseManager()
        try:
            profile = db.get_user_profile(user_id)
        finally:
            db.close()
        if profile is None:
            self.auth_status_label.configure(
                text="Sign in failed: account no longer exists.",
                text_color="red"
            )
            return False

        user_id = int(user_id)
        if self.authenticated_user_id is not None and self.authenticated_user_id != user_id:
            if self.session_page is not None and self.session_page.session_id is not None:
                messagebox.showwarning(
                    "Session Still Running",
                    "Stop the current Productivity Session before signing in as another account.",
                    parent=self
                )
                return False
            for page in (self.blocker_page, self.session_page):
                if self._exists(page):
                    try:
                        page.destroy()
                    except Exception:
                        pass
            self.blocker_page = None
            self.session_page = None

        self.authenticated_user_id = user_id
        self.authenticated_user_name = profile[2] or user_name
        self._update_auth_controls()
        self.after(100, lambda: self.show_page("Dashboard"))
        return True

    def sign_out(self):
        if self.authenticated_user_id is None:
            return

        if self.session_page is not None and self.session_page.session_id is not None:
            messagebox.showwarning(
                "Session Still Running",
                "Stop your Productivity Session before signing out.",
                parent=self
            )
            return

        if self.blocker_page is not None:
            try:
                self.blocker_page.stop_monitoring()
            except Exception:
                pass

        for page in (self.blocker_page, self.session_page):
            if self._exists(page):
                try:
                    page.destroy()
                except Exception as error:
                    print("Sign Out Cleanup Error:", error, flush=True)

        self.blocker_page = None
        self.session_page = None
        self.authenticated_user_id = None
        self.authenticated_user_name = None
        self.hide_persistent_pages()
        self.clear_temporary_pages()
        self.current_page = None
        self._update_auth_controls()
        self.show_page("Face Verification" if self.has_registered_accounts() else "Registration")

    def ensure_session_page(self):
        if self.authenticated_user_id is None:
            raise RuntimeError("Sign in is required before starting a productivity session.")
        if not self._exists(self.session_page):
            self.session_page = SessionPage(
                self.content,
                authenticated_user_id=self.authenticated_user_id,
                authenticated_user_name=self.authenticated_user_name
            )
        return self.session_page

    def ensure_blocker_page(self):
        session_page = self.ensure_session_page()
        if not self._exists(self.blocker_page):
            self.blocker_page = BlockerPage(
                self.content,
                session_page=session_page
            )
        else:
            self.blocker_page.session_page = session_page
        return self.blocker_page

    def persistent_pages(self):
        return tuple(
            page for page in (
                self.session_page,
                self.blocker_page
            )
            if page is not None
        )

    def hide_persistent_pages(self):
        for page in self.persistent_pages():
            try:
                if self._exists(page):
                    page.pack_forget()
            except Exception as error:
                print("Page Hide Error:", error, flush=True)

    def clear_temporary_pages(self):
        persistent = set(self.persistent_pages())
        try:
            children = list(self.content.winfo_children())
        except Exception:
            children = []

        for widget in children:
            if widget in persistent:
                continue
            try:
                widget.destroy()
            except Exception as error:
                print("Page Cleanup Error:", error, flush=True)

    def show_page(self, page_name):
        if self._closing:
            return

        if page_name in self.PROTECTED_PAGES and self.authenticated_user_id is None:
            has_accounts = self.has_registered_accounts()
            self.auth_status_label.configure(
                text=(
                    "Sign in required before opening this feature."
                    if has_accounts else "Create an account before using this feature."
                ),
                text_color="orange"
            )
            page_name = "Face Verification" if has_accounts else "Registration"

        if self.current_page == page_name:
            return

        self.hide_persistent_pages()
        self.clear_temporary_pages()

        persistent = {
            "Productivity Session": self.ensure_session_page,
            "Smart App Blocker": self.ensure_blocker_page
        }

        if page_name in persistent:
            page = persistent[page_name]()
            if page_name == "Productivity Session":
                page.refresh_users()
            page.pack(fill="both", expand=True)
            self.current_page = page_name
            return

        if page_name == "Procrastination Tracker":
            page = ProcrastinationPage(
                self.content,
                session_page=self.ensure_session_page(),
                authenticated_user_id=self.authenticated_user_id
            )
            page.pack(fill="both", expand=True)
            self.current_page = page_name
            return

        if page_name == "Dashboard":
            page = DashboardPage(self.content, user_id=self.authenticated_user_id)
        elif page_name == "Reports":
            page = ReportsPage(self.content, user_id=self.authenticated_user_id)
        elif page_name == "Registration":
            page = RegisterPage(
                self.content,
                on_account_created=self.on_account_created,
                authenticated_user_id=self.authenticated_user_id,
                on_profile_updated=self.on_profile_updated
            )
        elif page_name == "Face Verification":
            page = VerifyPage(self.content, on_authenticated=self.on_login_success)
        elif page_name == "Settings":
            page = SettingsPage(self.content)
        else:
            return

        page.pack(fill="both", expand=True)
        self.current_page = page_name

    def on_close(self):
        if self._closing or self._shutdown_complete:
            return

        self._closing = True
        print("Closing FocusVision AI...", flush=True)

        ordered_pages = [
            self.blocker_page,
            self.session_page
        ]
        try:
            children = list(self.content.winfo_children())
        except Exception:
            children = []
        for widget in children:
            if widget not in ordered_pages:
                ordered_pages.append(widget)

        for page in ordered_pages:
            if page is None:
                continue
            try:
                if self._exists(page):
                    page.destroy()
            except Exception as error:
                print("Page Shutdown Error:", error, flush=True)

        self.blocker_page = None
        self.session_page = None

        db = None
        try:
            db = DatabaseManager()
            recovered = db.recover_abandoned_sessions()
            if recovered:
                print(
                    f"Closed {recovered} unfinished session(s) during shutdown.",
                    flush=True
                )
        except Exception as error:
            print("Final Database Cleanup Error:", error, flush=True)
        finally:
            if db is not None:
                db.close()
            self._shutdown_complete = True
            try:
                self.quit()
            except Exception:
                pass
            try:
                super().destroy()
            except Exception as error:
                print("Window Shutdown Error:", error, flush=True)


def main():
    instance_lock = AppInstanceLock()
    if not instance_lock.acquire():
        print(
            "FocusVision AI is already running. Close the existing window before starting another instance.",
            flush=True
        )
        return 1

    app = None
    try:
        app = FocusVisionApp()
        app.mainloop()
        return 0
    except KeyboardInterrupt:
        print("Keyboard interrupt received. Shutting down...", flush=True)
        return 130
    except Exception as error:
        print("Fatal Application Error:", error, flush=True)
        return 1
    finally:
        if app is not None and not app._shutdown_complete:
            try:
                app.on_close()
            except Exception as error:
                print("Emergency Shutdown Error:", error, flush=True)

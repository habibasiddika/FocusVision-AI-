# FocusVision AI

A Python desktop application (CustomTkinter + SQLite + OpenCV + DeepFace) with face-based account registration and sign-in,
productivity sessions, application usage tracking, idle-time monitoring, and personal reports.
It runs on Ubuntu/Linux and Windows, on the CPU only (no GPU, no paid API).

## Account access: Sign Up → Secure Sign In → Use the app

* On a fresh installation with no accounts, the application opens **Registration**.
* Registration requires a name, a password/PIN (at least 6 characters), confirmation of the password/PIN, and a clear photo containing exactly one face.
* The password/PIN is stored only as a salted PBKDF2-SHA256 hash. The application also stores a SHA-256 hash of the exact original photo file bytes.
* After registration, keep the exact original photo file. The application also saves a copy under `database/auth_photos/` when possible; you must manually choose the original or this exact saved copy every time you sign in. Do not crop, edit, resize, or re-save the login photo: even a visually identical re-encoded file has different bytes and will be rejected.
* Sign In requires **both** the correct password/PIN and the exact same original photo file. The user must manually upload/select that file on every sign-in; the application never auto-loads the stored copy as the photo factor. A different photo of the same person is rejected. A similar-looking person's photo is also rejected because the file hash differs.
* Accounts created before password/photo protection existed need a one-time upgrade. For that one-time upgrade only, the old saved face embedding is checked; the password/PIN and exact photo file entered during that step become the new credentials. All later sign-ins require both factors.
* Until sign-in succeeds, Dashboard, Productivity Session, Smart App Blocker, Procrastination Tracker, Reports, and Settings remain locked. Registration and Sign In remain available.
* After successful verification, the sidebar shows the signed-in name and User ID. Productivity sessions are saved under that signed-in User ID.
* Use **Sign Out** to lock protected pages again. Stop an active Productivity Session before signing out.

**Security limitation:** exact-photo matching proves possession of the exact registered file, not that the real person is physically present. Anyone who obtains both the exact photo file and the password/PIN can sign in. This is not liveness detection or a substitute for a hardware-backed authentication factor.

## Pages

| Page | What it does |
|------|--------------|
| Dashboard | Personal totals for the signed-in account's finished sessions and application usage |
| Registration | **Register** a new account, or **Update Profile** of an existing account |
| Face Verification | Sign in only when the password/PIN and exact registered photo file both match the selected User ID |
| Smart App Blocker | Warns when chosen applications are used longer than a limit (needs a running session) |
| Procrastination Tracker | Live Active/Idle state and the idle share of recent sessions |
| Reports | Signed-in user's sessions: Total Session Time, Active Time, Idle Time, Application Usage |
| Settings | Appearance and scaling |
| Productivity Session | Start / Stop Session with automatic tracking (no camera) |

## Install and run on Ubuntu / Linux

Install the system packages once:

```bash
sudo apt update
sudo apt install python3-venv python3-tk python3-pyatspi libglib2.0-bin
```

Start the application from the project folder:

```bash
cd FocusVision-AI
chmod +x run.sh        # only if needed
./run.sh
```

The first run creates `.venv` and installs `requirements.txt` (internet needed). To repair or reinstall the
packages later: `./run.sh --setup`.

Manual alternative:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

## Install and run on Windows

1. Install Python 3 from https://www.python.org/downloads/ (tick **Add python.exe to PATH**).
2. Open the project folder `FocusVision-AI` and double-click `run.bat`.
   (Or in PowerShell: `.\run.bat`. To repair the packages: `.\run.bat setup`.)

Manual alternative (PowerShell):

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

The first face registration downloads the FaceNet model (about 90 MB) into the `.deepface` folder in your
home directory. The stronger RetinaFace detector is downloaded the first time it is needed.

## Registration: Register vs Update Profile

* **Register** creates a **new** account. It needs a name, a confirmed password/PIN, and a photo with exactly one detectable face. If the same
  face already belongs to an account, nothing is created and the message names that account.
* **Update Profile** changes the currently signed-in account:
  1. While signed in, the dropdown shows your account as `Name (ID: n)`.
  2. Edit the name if you want, choose a new photo, and optionally enter a confirmed replacement password/PIN. Leave both password fields blank to keep the current one.
  3. Click **Update Profile**. The new exact photo file becomes the sign-in photo; keep its saved copy under `database/auth_photos/`.

  The account is found from the **selected User ID**, never from the new photo, so a photo that looks very different
  from the old one works. User ID, account key, creation date, sessions and usage history stay unchanged. The only
  check is that the new face does not already belong to a *different* account. If it does, the update stops and
  nothing changes.
* If no face can be detected, nothing is written to the database.

**Camera is optional.** It never starts by itself. Upload Photo always works. *Take Photo (optional)* opens a window
where you choose a camera number, press *Start Camera*, then *Capture Photo*. With DroidCam on Linux the phone
appears as an extra camera number (try 0 to 5). The camera is released when the window closes.

## Productivity Session

No camera is used. Press **Start Session**, keep working, and open any other page; tracking continues in the
background until you press **Stop Session** (or close the application, which saves the session).

* **Active / Idle** is decided automatically from keyboard and mouse input. You are *Idle* after 60 seconds without
  input, while the screen is locked, or while the computer sleeps. Opening the application does not count as activity.
* **Application usage** is tracked independently: the foreground application continues accumulating usage even
  when keyboard/mouse inactivity causes the Activity monitor to show Idle. This covers passive use such as watching
  a movie or lecture. It measures which app is in front, not whether the user is paying attention.
* Progress is saved every 15 seconds. A session is closed and saved only once.

Limits you should know about: this is an estimate from input devices. Reading or thinking without touching the
keyboard or mouse for more than a minute is counted as idle, and short pauses under a minute count as active.
On Linux, idle time comes from GNOME (`gdbus`, works on Wayland and X11) or, on X11 only, from the XScreenSaver
extension; application names come from AT-SPI. If a desktop does not provide these, the session still runs and
Reports shows "Not measured" instead of a guess.

## Data

* The SQLite database is created automatically on first start at `database/focusvision.db`.
  It holds users, face data, salted password hashes, exact-photo hashes, sessions and application usage. Keep it private and back it up.
* An exact login photo copy may be retained under `database/auth_photos/` (for example, when the photo was captured using the optional camera). It is not auto-selected at sign-in; the user must manually choose the exact file. Keep this folder together with the database if you rely on that saved copy.
* Old databases are upgraded in place; users, IDs and sessions are never removed.
* The database file is not part of the submission package.

## Tests

From the project folder, with the virtual environment active:

```bash
python -m unittest discover -s tests -v
```

GUI tests need a display. On a Linux machine without a desktop use `xvfb-run -a python -m unittest discover -s tests`.
They are skipped automatically when no display exists. To also run the real FaceNet tests (downloads the model):
`FOCUSVISION_FACE_TESTS=1 python -m unittest discover -s tests -v`. All tests use temporary databases.

## Project layout

```
main.py                 window, sidebar, page switching
gui/                    one file per page
database/db_manager.py  SQLite access (users, sessions, app usage)
face_detection/         FaceNet verification, age/gender models (Take Photo preview)
app_tracking/           foreground-app trackers, idle detection, activity monitor (Linux and Windows separate)
app_blocker/            usage-limit rules
tests/                  automated tests
```

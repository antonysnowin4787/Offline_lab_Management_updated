# Offline Lab Management System

A web-based system for running programming lab sessions **entirely offline**. One computer in the lab acts as the server; every other computer opens the system in a web browser using the server's local IP address. No internet connection is needed.

## Goal

The aim of this project is to let a teacher **manage and interact with all the students in the lab from her own place**, without walking from desk to desk.

From her own computer, the teacher should be able to:

- **See** every student's code live, with online status and activity.
- **Check** student work by running it and seeing the output.
- **Verify** a student's finished work.
- **Instruct** the whole class or send a **private message** to one student.
- **Control** the session with exam mode.
- **Detect** suspicious behaviour: copy-paste attempts, tab switching, leaving fullscreen, similar code between students.

Students get a simple browser workspace where they write and run C, C++, Java and Python programs and see the output right there.

> Monitoring covers the **application in the browser** (code, output, tab and fullscreen events). It does **not** capture the full desktop screen.

## Status

| Area | Status |
|---|---|
| Student login, editor, run code (Python, C, C++, Java) | Implemented, needs testing |
| Live code view for teachers | Implemented, needs testing |
| Verify students | Implemented, needs testing |
| Copy, paste, dev tools, tab switches, leaving fullscreen: blocked where possible and **counted per student** on the teacher dashboard | Tested (browser-side only) |
| Teacher announcements: whole class or one student, pop-up with "Seen by N / M" | Tested |
| Program input (`input()`, `scanf`, `Scanner`) via the "Program input" box | Tested |
| Each student's last run (input, output, errors) on the teacher's detail panel | Tested |
| Code runs with time, memory and output limits, a clean environment, and at most 4 programs at once | Tested on Windows |
| Windows: student code (and compiling) runs as the restricted `labrunner` account: no access to the project folder, no network | Tested |
| Fully offline code editor (Monaco served from `static/lib`) | Tested |
| Light/dark mode switch (bottom-left) and mouse-following background | Tested |

See `PROJECT_HANDOVER.md` for the full audit, known bugs and roadmap.

## Requirements

- Python 3.10+
- PostgreSQL
- `gcc` and `g++` (C and C++ programs)
- Java JDK (Java programs)
- A modern browser on every lab computer
- All computers on the same local network

## Setup

### 1. Install Python packages

```
pip install -r requirements.txt
```

If it shows errors on Linux, try adding `--break-system-packages`.

### 2. Install the browser libraries (once, needs internet)

The code editor and the live-update library are served from `static/lib`, which is not stored in git:

```
cd static/lib
npm install
```

After this the lab works without internet.

### 3. Create the database

In `psql`, as the `postgres` user (pick your **own** password):

```sql
CREATE USER labuser WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE lab_monitor OWNER labuser;
```

### 4. Generate a secret key

```
python -c "import secrets; print(secrets.token_hex(32))"
```

### 5. Create a `.env` file in the project root

```
SECRET_KEY="paste_the_generated_key_here"
DATABASE_URL=postgresql://labuser:your-password@localhost:5432/lab_monitor
FLASK_PORT=5001
ADMIN_PASSWORD=choose-an-admin-password
```

Never share or commit this file. Use a different `SECRET_KEY` on each machine.
The app refuses to start without `SECRET_KEY` (32+ characters) and `DATABASE_URL`; without `ADMIN_PASSWORD` the admin page stays closed.

To give the database user a long random password (saved straight into `.env`):

```
python tools/rotate_db_password.py                  # uses the current password from .env
python tools/rotate_db_password.py --as-superuser   # if that password no longer works: asks for the 'postgres' password
```

### 5b. Windows: run student code under a restricted account (recommended)

Close `.env` in any editor, then in PowerShell opened with **Run as administrator**:

```
powershell -ExecutionPolicy Bypass -File tools\setup_runner.ps1
```

This creates a hidden local account `labrunner` (random password, stored only in `.env`), copies Python to `C:\LabRunner`, blocks the account from the project folder, and adds Windows Firewall rules so student programs (that Python, Java, compiled C/C++) have no network. Restart the server; it prints `Student code runs as the restricted account 'labrunner'`. Undo with `tools\setup_runner.ps1 -Uninstall`.

Without it, student code still runs with all the limits below, but as the server's own Windows user.

### 6. Create the tables and sample data, then start

```
python setup_db.py   # creates all tables, then adds sample teachers, classrooms and students
python app.py        # start the server
```

Both scripts create any missing tables and columns automatically (see `db_schema.py`), so they are safe to run on a new or an existing database. Existing data is never changed.

### 7. Connect

- **Teacher and students:** `http://<SERVER_IP>:5001` (the server prints its IP at startup)
- **Admin (server machine only):** `http://127.0.0.1:5001/admin/login`
- **Health check:** `http://127.0.0.1:5001/test`

Allow port 5001 through the server's firewall so other computers can connect.

## Default accounts (sample data only)

Created by `setup_db.py` for testing. **Change every password before real use.**

| Role | Username | Classroom code |
|---|---|---|
| Admin | `admin` | server machine only |
| Teacher | `teacher`, `annie`, `john` | `A2` or `B4` |
| Student | `student1` to `student4` | `A2` (1 and 2), `B4` (3 and 4) |

Default passwords are listed in `setup_db.py`. Treat them as public and replace them.

### Full test lab (4 sections, 80 students)

```
python reset_passwords.py
```

| Role | Usernames | Password | Classroom code |
|---|---|---|---|
| Teacher | `teacher1` … `teacher4` | `teach123` | `A1` … `A4` (teacher1 → A1, and so on) |
| Student | `a1-01` … `a1-20`, `a2-01` … `a4-20` (lowercase) | `12345` | the section in the ID (`a3-07` → `A3`) |

Safe to run again: missing accounts are created and existing ones get their password reset. Nothing is deleted.
To set one new password for **every** account instead, run `python reset_passwords.py --reset-all`.

## How a lab session works

1. The teacher logs in with username, password and the classroom code.
2. Students log in with their ID, password and the same classroom code.
3. Students open a workspace, choose a language, write code and press **Run**.
4. The teacher dashboard shows every student's code live, with warnings, similarity alerts and version history.
5. The teacher inspects, runs and verifies students, and sees how many times each one tried to copy, paste, open dev tools, switch tabs or leave fullscreen.
6. After the lab, the teacher can export submissions as a ZIP.

## Project layout

```
app.py              backend: routes, WebSocket events, database, code execution, admin
db_schema.py        database tables and upgrades (init_db), used by app.py and setup_db.py
setup_db.py         creates tables and sample data
reset_passwords.py  password reset helper
templates/          login, student_portal, student, teacher, monitoring, admin pages
static/lib/         locally installed JS libraries (socket.io-client, monaco-editor)
requirements.txt    Python dependencies
```

## Known limitations

- Program input must be typed into the "Program input" box before pressing Run; it is not interactive while the program runs.
- GUI programs (tkinter, turtle) and matplotlib graphs cannot run on the server.
- Student code runs in a Windows Job Object: 5 s, 256 MB, one process (it cannot start other programs), 64 KB output, no server settings in its environment, everything killed at the end. With step 5b it also runs as `labrunner`, which cannot read the project folder and has no network.
- `labrunner` can still read what every Windows user can read, and write to shared places such as `C:\Users\Public`. Keep exam material out of those.
- The firewall rules block network access for the server's Java for every user, not only students.
- If the `labrunner` sign-in ever fails (for example `.env` was overwritten), running code switches off with a message until `setup_runner.ps1` is run again and the server restarted.
- Copy-paste and developer-tools checks happen in the browser and are a deterrent, not a guarantee.
- The server must stay on for the whole session; if it crashes, active sessions are lost.
- No internet means no `pip install` during a session. Install everything beforehand.

## Tests

Run all tests from the project folder (the database must be running):

```
venv\Scripts\python -m unittest discover -s tests -t .
```

They take about 20 seconds and use only their own throwaway classrooms `ZZTEST1` / `ZZTEST2`
(created at the start, deleted at the end), so real classes are never touched.

| File | What it checks |
|---|---|
| `tests/test_auth.py` | Student, teacher and admin login and logout |
| `tests/test_permissions.py` | Teachers only see and change their own classroom; students only themselves |
| `tests/test_announcements.py` | Announcements, "seen" counts, late delivery, live updates per classroom |
| `tests/test_runner.py` | Running code: input, limits, hidden settings; the restricted account (when set up) |

Run them after every change, before a lab session.

### Load test (a full lab)

```
venv\Scripts\python tests\load\run_load_test.py
```
Simulates 80 students in 4 classes for 2 minutes (needs Node.js): everyone logs in
at once, types, saves, runs programs and triggers the odd warning while 4 teachers
watch. It uses its own server on port 5098 and throwaway `ZZLOAD` classes, and prints
timings. Options: `--students`, `--minutes`, `--keys-per-sec`, `--profile FILE`.

Last result on the lab server (80 students, 2 min): keystroke saved p50 6 ms /
p95 0.4 s, teacher sees typing p50 0.14 s / p95 0.5 s, program run p50 0.15 s,
login p95 1.3 s, server CPU 44% average, 92 MB memory, no errors or dropped
connections.

## Troubleshooting

| Problem | What to check |
|---|---|
| App hangs on start | PostgreSQL is not running |
| Database error on login | Credentials in `.env`; PostgreSQL running |
| Other PCs cannot connect | Same network, correct IP, firewall allows port 5001 |
| Editor looks plain with a "fallback" message | `static/lib/node_modules` is missing: run `npm install` in `static/lib` (step 2) |
| "The server is busy" when running code | More than `MAX_CONCURRENT_RUNS` (default 4) programs were running for 20 s; raise it in `.env` on a strong server |
| Student cannot log in | Student is not registered, wrong classroom code, or already logged in elsewhere |
| Cannot open admin page | Admin works only from the server computer (`127.0.0.1`) |

## Roadmap

1. Exam mode: it is only a stored flag today; nothing reads it yet.

Details are in `PROJECT_HANDOVER.md`.

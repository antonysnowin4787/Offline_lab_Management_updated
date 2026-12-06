# Offline Lab Management System

A web-based system for running programming lab sessions **entirely offline**. One computer in the lab acts as the server; every other computer opens the system in a web browser using the server's local IP address. No internet connection is needed.

## Goal

The aim of this project is to let a teacher **manage and interact with all the students in the lab from her own place**, without walking from desk to desk.

From her own computer, the teacher should be able to:

- **See** every student's code live, with online status and activity.
- **Check** student work by running it and seeing the output.
- **Verify** a student's finished work.
- **Instruct** the whole class or send a **private message** to one student.
- **Control** the session by locking or unlocking students and enabling exam mode.
- **Detect** suspicious behaviour: copy-paste attempts, tab switching, leaving fullscreen, similar code between students.

Students get a simple browser workspace where they write and run C, C++, Java and Python programs and see the output right there.

> Monitoring covers the **application in the browser** (code, output, tab and fullscreen events). It does **not** capture the full desktop screen.

## Status

| Area | Status |
|---|---|
| Student login, editor, run code (Python, C, C++, Java) | Implemented, needs testing |
| Live code view for teachers | Implemented, needs testing |
| Lock, unlock, verify students | Implemented, needs testing |
| Copy-paste and tab-switch warnings (3 warnings = auto-lock) | Implemented (browser-side only) |
| Teacher messages: instructions, broadcast, private | **Not implemented yet** |
| Live student run output on teacher screen | **Not implemented yet** |
| Fully offline code editor | **Partial**: the Monaco editor currently loads from the internet; offline it falls back to a plain text box |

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

### 2. Create the database

In `psql`, as the `postgres` user (pick your **own** password):

```sql
CREATE USER labuser WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE lab_monitor OWNER labuser;
```

### 3. Generate a secret key

```
python -c "import secrets; print(secrets.token_hex(32))"
```

### 4. Create a `.env` file in the project root

```
SECRET_KEY="paste_the_generated_key_here"
DATABASE_URL=postgresql://labuser:your-password@localhost:5432/lab_monitor
FLASK_PORT=5001
```

Never share or commit this file. Use a different `SECRET_KEY` on each machine.

### 5. First start, then sample data

The tables are created when `app.py` starts, so use this order on a fresh database:

```
python app.py        # start once so the tables are created, then stop it with Ctrl+C
python setup_db.py   # add sample teachers, classrooms and students
python app.py        # start the server for real
```

> Known issue: some columns used by the login code (`is_logged_in`, `online_status`) may be missing from a brand-new database. If student login shows a "database error", see `PROJECT_HANDOVER.md` item B2.

### 6. Connect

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

## How a lab session works

1. The teacher logs in with username, password and the classroom code.
2. Students log in with their ID, password and the same classroom code.
3. Students open a workspace, choose a language, write code and press **Run**.
4. The teacher dashboard shows every student's code live, with warnings, similarity alerts and version history.
5. The teacher inspects, runs, verifies, locks or unlocks students.
6. After the lab, the teacher can export submissions as a ZIP.

## Project layout

```
app.py              backend: routes, WebSocket events, database, code execution, admin
setup_db.py         sample data (run after tables exist)
reset_passwords.py  password reset helper
templates/          login, student_portal, student, teacher, monitoring, admin pages
static/lib/         locally installed JS libraries (socket.io-client, monaco-editor)
requirements.txt    Python dependencies
```

## Known limitations

- Programs that wait for keyboard input (`input()`, `scanf`) are not supported yet.
- GUI programs (tkinter, turtle) and matplotlib graphs cannot run on the server.
- Code runs on the server **without a security sandbox**. Only use it with trusted students until isolation is added.
- Copy-paste and developer-tools checks happen in the browser and are a deterrent, not a guarantee.
- The server must stay on for the whole session; if it crashes, active sessions are lost.
- No internet means no `pip install` during a session. Install everything beforehand.

## Troubleshooting

| Problem | What to check |
|---|---|
| App hangs on start | PostgreSQL is not running |
| Database error on login | Credentials in `.env`; missing columns (see step 5) |
| Other PCs cannot connect | Same network, correct IP, firewall allows port 5001 |
| Editor looks plain with a "fallback" message | Offline mode: the Monaco editor could not load; typing still works |
| Student cannot log in | Student is not registered, wrong classroom code, or already logged in elsewhere |
| Cannot open admin page | Admin works only from the server computer (`127.0.0.1`) |

## Roadmap

1. Fix database setup and Socket.IO authorization.
2. Sandbox code execution.
3. **Teacher messaging** (instructions, broadcast, private messages).
4. Show student run output live to the teacher.
5. Support program input, serve the editor locally, add tests.

Details are in `PROJECT_HANDOVER.md`.

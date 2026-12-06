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
```

Never share or commit this file. Use a different `SECRET_KEY` on each machine.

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
- Student code runs with limits (5 s, 256 MB, 64 KB output, no server settings or passwords in its environment, whole process tree killed), but **as the same OS user as the server**, so it can still read files that user can read (including `.env`). For real isolation, run the server under a low-privilege account or in a container.
- The admin login is fixed in `app.py` (`admin` / `admin123`) and only works from the server computer. Change it before real use.
- Copy-paste and developer-tools checks happen in the browser and are a deterrent, not a guarantee.
- The server must stay on for the whole session; if it crashes, active sessions are lost.
- No internet means no `pip install` during a session. Install everything beforehand.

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

1. Run student code under a separate low-privilege OS account or container.
2. Move the admin password out of the code.
3. Automated tests in the repository.

Details are in `PROJECT_HANDOVER.md`.

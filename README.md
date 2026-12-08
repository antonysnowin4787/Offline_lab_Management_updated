# Offline Lab Management System

**Run a programming lab from the teacher's desk, with no internet needed.**

One computer in the lab is the server. Every other computer opens the system in a
web browser using the server's local IP address. Students write and run C, C++, Java
and Python programs in the browser. The teacher sees everyone's code live, runs and
checks it, sends messages, and is told when something looks suspicious.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

`Python` · `Flask` · `Flask-SocketIO` · `PostgreSQL` · `Monaco editor` · `Windows Job Objects`

![Teacher dashboard: live code of every student, warning counts, version history and the selected student's last run](docs/screenshots/teacher-dashboard.png)

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/student-workspace.png" alt="Student workspace in dark mode: code, program input and output, with a teacher announcement on screen"></td>
    <td width="50%"><img src="docs/screenshots/login.png" alt="Login page for students and teachers"></td>
  </tr>
  <tr>
    <td align="center"><b>Student workspace</b>: run with input, see the output; the teacher's announcement pops up</td>
    <td align="center"><b>Login</b>: students and teachers sign in with a classroom code</td>
  </tr>
</table>

<details>
<summary>Teacher dashboard in dark mode</summary>

![Teacher dashboard in dark mode, a student with a paste attempt selected](docs/screenshots/teacher-dashboard-dark.png)

</details>

<sub>Screenshots use a demo classroom with made-up names.</sub>

---

## Why

In a lab of 80 students, a teacher spends the session walking from desk to desk.
This project lets the teacher **see and manage every student from their own computer**:

- **See** every student's code as they type, with online status and activity
- **Check** work by running it and seeing the output, input and errors of each student's last run
- **Verify** a student's finished work
- **Instruct** the whole class, or send a **private message** to one student
- **Detect** suspicious behaviour: copy and paste, tab switching, leaving fullscreen,
  developer tools, and pairs of students with very similar code

## Features

### For students
- Browser workspace with a full code editor (Monaco, served locally, so it works offline)
- Run C, C++, Java and Python, with a **Program input** box for `input()`, `scanf` and `Scanner`
- Automatic saving and a version history
- Announcements from the teacher pop up on screen
- Light and dark mode, with a background that follows the mouse

### For teachers
- Live dashboard of the whole class: code, status, warnings per type, version history
- Each student's last run (input, output, errors) in the detail panel
- Run any student's code from the dashboard
- Similarity report: the most similar pairs of programs in the class
- Announcements to the class or to one student, with "Seen by N / M"
- Filter to students with warnings; export all submissions as a ZIP
- Each teacher sees and changes **only their own classroom**

### For the administrator (server computer only)
- Add, edit and remove teachers, classrooms and students; move students between classes
- Only the admin can delete students or classrooms

### Safe code execution
Student programs are untrusted, so every run is limited:

| Limit | Value |
|---|---|
| Time | 5 s run, 15 s compile |
| Memory | 256 MB (Java 512 MB) |
| Processes | 1: a program cannot start other programs |
| Output | 64 KB |
| Programs at once | 4 (setting `MAX_CONCURRENT_RUNS`); one per student |
| Environment | clean: no database password or secret key |

On Windows the limits are enforced by a **Job Object**, and the whole process tree is
killed at the end. With the optional restricted account (setup step 5b), student code
also runs as a separate Windows user, `labrunner`, which **cannot read the project
folder** and has **no network** (Windows Firewall rules).

## How it works

For the full explanation of every part and how they connect, see
**[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)**.

```mermaid
flowchart LR
    subgraph Lab["Lab computers (browsers)"]
        S["Students<br/>editor · run · announcements"]
        T["Teachers<br/>live dashboard"]
    end
    subgraph Server["Server computer"]
        A["Flask + Socket.IO<br/>(eventlet)"]
        R["Code runner<br/>Job Object · labrunner account"]
        DB[("PostgreSQL")]
    end
    S -- "keystrokes, warnings (WebSocket)" --> A
    S -- "Run (HTTP)" --> A
    A -- "live class view, at most 1/s" --> T
    A --> R
    A <--> DB
```

- Every keystroke is saved straight away, in one database query.
- Snapshots (after 4 seconds without typing) save the code file and a version.
- Teachers receive at most one update per second per classroom.
- Every live event acts for the **logged-in user taken from the server session**,
  never for an ID the browser sends.

## Tested and measured

**54 automated tests** cover logins, permissions, announcements and the code runner.
They include tests showing that a student cannot change a classmate's code and that a
teacher cannot see another classroom.

**Load test with a full lab: 80 students in 4 classes for 2 minutes.** Everyone logs
in at once, types, saves, runs programs and triggers the odd warning while 4 teachers
watch:

| Measure | Typical (p50) | 95% within (p95) |
|---|---|---|
| Keystroke saved and confirmed | 6 ms | 0.4 s |
| Teacher sees a keystroke | 0.14 s | 0.5 s |
| Run a program | 0.15 s | 0.3 s |
| Log in | 0.4 s | 1.3 s |

Server CPU averaged 44% and memory stayed at 92 MB. There were no errors and no dropped
connections, and all 154 program runs gave correct output. The first version of this
test found the server falling 7 to 44 seconds behind. The fixes are in the commit
history.

## Requirements

- Python 3.10+ and PostgreSQL
- `gcc` and `g++` (C and C++), a Java JDK (Java)
- Node.js and npm, once, to install the editor libraries (and to run the load test)
- A modern browser on every lab computer, all on the same local network

## Setup

### 1. Install Python packages

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
```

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
The app refuses to start without `SECRET_KEY` (32+ characters) and `DATABASE_URL`;
without `ADMIN_PASSWORD` the admin page stays closed.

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

This creates a hidden local account `labrunner` (random password, stored only in `.env`),
copies Python to `C:\LabRunner`, blocks the account from the project folder, and adds
Windows Firewall rules so student programs (that Python, Java, compiled C/C++) have no
network. Restart the server; it prints `Student code runs as the restricted account 'labrunner'`.
Undo with `tools\setup_runner.ps1 -Uninstall`.

Without it, student code still runs with all the limits above, but as the server's own Windows user.

### 6. Create the tables and sample data, then start

```
python setup_db.py   # creates all tables, then adds sample teachers, classrooms and students
python app.py        # start the server
```

Both scripts create any missing tables and columns automatically (see `db_schema.py`),
so they are safe to run on a new or an existing database. Existing data is never changed.

### 7. Connect

- **Teacher and students:** `http://<SERVER_IP>:5001` (the server prints its IP at startup)
- **Admin (server computer only):** `http://127.0.0.1:5001/admin/login`
- **Health check:** `http://127.0.0.1:5001/test`

Allow port 5001 through the server's firewall so other computers can connect.

## Sample accounts

Created by `setup_db.py` for trying the system. **Change every password before real use.**

| Role | Username | Classroom code |
|---|---|---|
| Admin | `admin` (password from `ADMIN_PASSWORD`) | server computer only |
| Teacher | `teacher`, `annie`, `john` | `A2` or `B4` |
| Student | `student1` to `student4` | `A2` (1 and 2), `B4` (3 and 4) |

Sample passwords are in `setup_db.py`. Treat them as public and replace them.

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

## A lab session

1. The teacher logs in with username, password and the classroom code.
2. Students log in with their ID, password and the same classroom code.
3. Students choose a language, write code and press **Run**.
4. The teacher dashboard shows every student's code live, with warnings, similarity alerts and version history.
5. The teacher inspects, runs and verifies students, and sends announcements.
6. After the lab, the teacher exports the submissions as a ZIP.

## Tests

The database must be running. From the project folder:

```
venv\Scripts\python -m unittest discover -s tests -t .
```

About 20 seconds. The tests use only their own throwaway classrooms `ZZTEST1` / `ZZTEST2`
(created at the start, deleted at the end), so real classes are never touched.

| File | What it checks |
|---|---|
| `tests/test_auth.py` | Student, teacher and admin login and logout |
| `tests/test_permissions.py` | Teachers only see and change their own classroom; students only themselves |
| `tests/test_announcements.py` | Announcements, "seen" counts, late delivery, live updates per classroom |
| `tests/test_runner.py` | Running code: input, limits, hidden settings; the restricted account (when set up) |

### Load test

```
venv\Scripts\python tests\load\run_load_test.py
```

Simulates a full lab (default 80 students, 4 classes, 2 minutes; needs Node.js) against
its own server on port 5098, with throwaway `ZZLOAD` classes, and prints the timings above.
Options: `--students`, `--minutes`, `--keys-per-sec`, `--run-every`, `--profile FILE`.
Run it before a real lab on the actual server computer.

## Project layout

```
app.py                 backend: pages, live events, database, code runner, admin
sandbox_win.py         Windows Job Object and restricted-account process launcher
db_schema.py           database tables and upgrades, used by app.py and setup_db.py
setup_db.py            creates tables and sample data
reset_passwords.py     creates or resets the 80-student test lab
templates/             login, student portal, student workspace, teacher, monitoring, admin pages
static/css, static/js  light/dark theme and interactive background
static/lib/            locally installed JS libraries (socket.io-client, monaco-editor)
tools/                 setup_runner.ps1 (restricted account), rotate_db_password.py
tests/                 automated tests; tests/load/ the load test
docs/                  how it works, screenshots, project history
```

## Known limitations

- Program input is typed into the "Program input" box before pressing Run; it is not
  interactive while the program runs.
- GUI programs (tkinter, turtle) and matplotlib graphs cannot run on the server.
- Monitoring covers the system in the browser (code, output, tab and fullscreen
  events), not the whole desktop screen. Copy-paste and developer-tools checks are a
  deterrent, not a guarantee.
- `labrunner` can still read what every Windows user can read, and write to shared
  places such as `C:\Users\Public`. Keep exam material out of those.
- The firewall rules block network access for the server's Java for every user, not only students.
- If the `labrunner` sign-in fails (for example `.env` was overwritten), running code
  switches off with a message until `setup_runner.ps1` is run again and the server restarted.
- The server must stay on for the whole session.
- No internet means no `pip install` during a session: install everything beforehand.

## Troubleshooting

| Problem | What to check |
|---|---|
| App hangs on start | PostgreSQL is not running |
| Database error on login | Credentials in `.env`; PostgreSQL running |
| Other PCs cannot connect | Same network, correct IP, firewall allows port 5001 |
| Editor looks plain with a "fallback" message | `static/lib/node_modules` is missing: run `npm install` in `static/lib` (step 2) |
| "The server is busy" when running code | More than `MAX_CONCURRENT_RUNS` (default 4) programs waited 20 s; raise it in `.env` on a strong server |
| Student cannot log in | Not registered, wrong classroom code, or already logged in elsewhere |
| Cannot open admin page | Admin works only from the server computer (`127.0.0.1`) |

## Roadmap

1. Exam mode: today it is only a stored on/off switch per classroom; nothing reads it yet.
2. Limit repeated failed logins.

The original handover audit, from when this repository was taken over, is kept in
[`docs/PROJECT_HANDOVER.md`](docs/PROJECT_HANDOVER.md) as history. Most of the issues
it lists have since been fixed.

## License

[MIT](LICENSE) © 2026 antonysnowin4787 and contributors. You may use, change and share
this project, including commercially, as long as you keep the copyright notice and the
license text.

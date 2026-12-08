# How the Offline Lab Management System works

This document explains how the parts of the system fit together and what happens,
step by step, when people use it. For setup instructions, see the [README](../README.md).

Contents

1. [The big picture](#1-the-big-picture)
2. [The files and what each one does](#2-the-files-and-what-each-one-does)
3. [Accounts, roles and logging in](#3-accounts-roles-and-logging-in)
4. [Live updates: how the teacher sees typing](#4-live-updates-how-the-teacher-sees-typing)
5. [Running a program safely](#5-running-a-program-safely)
6. [Monitoring and anti-cheating](#6-monitoring-and-anti-cheating)
7. [Announcements](#7-announcements)
8. [What the teacher and the admin can do](#8-what-the-teacher-and-the-admin-can-do)
9. [The database](#9-the-database)
10. [Security, layer by layer](#10-security-layer-by-layer)
11. [Performance: how one server keeps up with 80 students](#11-performance-how-one-server-keeps-up-with-80-students)
12. [Tests](#12-tests)
13. [A whole lab session, start to finish](#13-a-whole-lab-session-start-to-finish)

---

## 1. The big picture

The lab has one **server computer** and many **lab computers**. Everything happens
over the lab's local network; nothing goes to the internet.

```mermaid
flowchart LR
    subgraph Browsers["Lab computers: only a web browser"]
        S["Student pages<br/>login · workspace"]
        T["Teacher pages<br/>dashboard · monitoring"]
    end
    subgraph Server["Server computer"]
        F["app.py<br/>Flask (pages, HTTP)<br/>+ Socket.IO (live events)"]
        R["Code runner<br/>sandbox_win.py"]
        DB[("PostgreSQL")]
        FS["lab_submissions/<br/>code files"]
    end
    S <-- "HTTP + WebSocket" --> F
    T <-- "HTTP + WebSocket" --> F
    F --> R
    F <--> DB
    F --> FS
```

There are two ways the browsers talk to the server:

| Channel | Used for | Example |
|---|---|---|
| **HTTP requests** (normal web requests) | Pages, logins, one-off actions that return an answer | Logging in, pressing **Run**, exporting a ZIP |
| **WebSocket** (via Socket.IO, a connection that stays open) | Things that happen continuously, in both directions | Every keystroke going to the server; the teacher's live view coming back |

The server program is `app.py`. It is a **Flask** web application with
**Flask-SocketIO** for the live connection, and it runs on **eventlet**, which
lets one Python process handle hundreds of open connections at once (more on that
in [section 11](#11-performance-how-one-server-keeps-up-with-80-students)).
All data lives in **PostgreSQL**. Student programs run as separate, locked-down
processes, started by the code runner.

---

## 2. The files and what each one does

| File | Role |
|---|---|
| `app.py` | The whole backend: pages, login, live events, database access, code runner, teacher and admin actions |
| `sandbox_win.py` | Windows-only: starts student programs inside a **Job Object** (memory, process and CPU limits) and, if set up, as the restricted `labrunner` account |
| `db_schema.py` | The list of database tables and upgrades. `init_db()` creates whatever is missing; it never deletes data |
| `setup_db.py` | Creates the tables and some sample accounts |
| `reset_passwords.py` | Creates or resets a full test lab: 4 teachers and 80 students |
| `templates/login.html` | The start page with student and teacher login |
| `templates/student_portal.html` | The student's landing page after login |
| `templates/student.html` | The student workspace: editor, Run, program input, output, version history, anti-cheating checks, announcement pop-ups |
| `templates/teacher.html` | The teacher dashboard: live student cards, detail panel, announcements, verify, run, reset, export |
| `templates/monitoring.html` | Classroom statistics |
| `templates/admin.html` | Admin page for teachers, classrooms and students |
| `static/css/theme.css`, `static/js/theme.js` | Light and dark mode, and the background that follows the mouse |
| `static/lib/` | Browser libraries installed with `npm install`: the Monaco code editor and the Socket.IO client. Served from the server, so no internet is needed |
| `tools/setup_runner.ps1` | One-time Windows setup of the restricted `labrunner` account, its folders and firewall rules |
| `tools/rotate_db_password.py` | Gives the database user a new random password and saves it in `.env` |
| `tests/` | Automated tests; `tests/load/` holds the 80-student load test |
| `.env` | Secrets and settings (secret key, database address, admin password). Never committed |

---

## 3. Accounts, roles and logging in

There are three roles: **student**, **teacher** and **admin**.

### How the server remembers who you are

After a successful login, the server stores the role and ID (for example
`role = student`, `student_id = a1-07`) in a **session cookie**. Flask signs the cookie
with `SECRET_KEY`, so a browser can read it but cannot change it without the server
noticing. Every later request, and the live WebSocket connection, carries this
cookie. **The server always takes the user's identity from this cookie, never from an
ID the page sends.** This matters because anyone can edit what their browser sends.

### Student login (`POST /login/student`)

1. The student types their ID, password and the **classroom code**.
2. The server finds the student by ID (case doesn't matter: `A1-07` = `a1-07`).
   Only pre-registered students can log in.
3. It checks the password against the stored **bcrypt hash**. Passwords are never
   stored as plain text. Checking takes about 0.25 s and runs in a separate thread
   so it doesn't hold up anyone else.
4. It checks that the classroom code belongs to the student's own classroom.
5. **One device at a time:** if the student is already logged in and was active
   in the last 30 seconds, the login is refused. If the other session has been
   quiet for longer (for example a computer that crashed), the old session is
   released and the login goes ahead.
6. The cookie is set and the student goes to the portal, then the workspace.

### Teacher login (`POST /login/teacher`)

The teacher gives a username, password and a classroom code. The dashboard then shows
**only that classroom**. Every teacher action on the server checks the classroom
saved at login (helper `teacher_classroom()`), so a teacher cannot see or change
another class, even by editing requests by hand.

### Admin login (`/admin/login`)

The admin page only answers requests coming from the server computer itself
(`127.0.0.1`); from any other computer it shows "not found". The password comes
from `ADMIN_PASSWORD` in `.env`. Without it, the admin page stays closed.

### Logging out

`/logout` clears the cookie and marks the student as logged out. Closing the
browser also counts: when the live connection drops, the student is shown as
offline.

---

## 4. Live updates: how the teacher sees typing

### Rooms

Socket.IO can group connections into **rooms** and send a message to one room.
The system uses two kinds:

| Room | Who is in it | What goes there |
|---|---|---|
| The student's ID, e.g. `a1-07` | That student's browser | Their own state, private announcements |
| `teachers_<classroom id>` | The teachers watching that classroom | The live view of the class |

Rooms are what keep classes apart: an update about class A1 is only sent to A1's teachers.

### Connecting

When a page opens, it opens the WebSocket and sends:

- `register_student`: the server puts the connection in the student's room, marks
  them **online**, sends back their saved state, sends any announcements they missed,
  and tells their teacher.
- `register_teacher`: the server puts the connection in the classroom's teacher room
  and sends the full class view and the list of announcements.

### The live events

| Event | Sent by | Sent to | Meaning |
|---|---|---|---|
| `code_update` | student page | server | The code changed (every keystroke), or a snapshot (after 4 s without typing) |
| `status_update` | student page | server | Activity: `idle`, `active`, or a warning such as `tab_switched` |
| `student_state` | server | that student | Their state: code, warnings, versions, verified or not |
| `teacher_state` | server | classroom's teachers | The whole class: every student's code, status, counters, last run, similarity |
| `teacher_action` | teacher page | server | Verify a student |
| `send_announcement` | teacher page | server | A message for the class or one student |
| `announcement` | server | students | Shows the pop-up |
| `announcement_seen` | student page | server | The student clicked "Got it" |
| `announcements` | server | teachers | The list of announcements with "Seen by N / M" |
| `teacher_assigned` | server | students | Shows the teacher's name on the student page |

### One keystroke, start to finish

```mermaid
sequenceDiagram
    participant S as Student browser
    participant A as app.py
    participant DB as PostgreSQL
    participant T as Teacher browser
    S->>A: code_update {code}
    A->>DB: UPDATE sessions SET code=… RETURNING classroom_id (1 query)
    A-->>S: student_state {code, status: active}  ("Synced")
    A->>A: broadcast_teacher_state(classroom)
    Note over A: at most 1 update per second per class.<br/>Changes inside that second are sent together at the end of it.
    A->>DB: read the whole class + recent versions (2 queries)
    A-->>T: teacher_state {students: {...}, similarities, alerts}
```

In detail:

1. The editor (Monaco) fires a change event and the page sends `code_update`.
2. The server takes the student's ID from the session cookie and runs **one query**
   that saves the code and returns the classroom.
3. It replies to the student with a small `student_state` (the page shows "Synced").
4. It asks for a teacher update. To keep the server fast, each classroom gets **at
   most one `teacher_state` per second**. If an update is asked for during that
   second, it is sent when the second ends, so the teacher always sees the latest
   code, at most about a second late.
5. After 4 seconds without typing, the page sends a **snapshot**: the server also
   writes the code to a file in `lab_submissions/student_<id>/`, saves a numbered
   **version** in the database (the version history), and sends the student their
   full state.

---

## 5. Running a program safely

Student programs are **untrusted**. They might loop forever, use all the memory,
start other programs, flood the output, read secret files or reach the network,
by accident or on purpose. The code runner contains all of this.

### What happens when a student presses Run

```mermaid
sequenceDiagram
    participant S as Student browser
    participant A as app.py (/run)
    participant R as Runner
    participant P as Student program
    S->>A: POST /run {language, code, stdin}
    A->>A: checks: logged in, own ID, language, input ≤ 64 KB, not already running
    A->>R: execute_code()
    R->>R: wait for a free place (max 4 at once, up to 20 s)
    R->>P: compile if needed (C, C++, Java), then run with limits
    P-->>R: output, errors, exit code (or stopped by a limit)
    R-->>A: result
    A->>A: save as "last run" (input, output, errors)
    A-->>S: {output, error, return_code}
    A-->>A: teacher update: the last run appears on the dashboard
```

1. **Checks.** The student must be logged in and running as themselves, use a
   supported language, give at most 64 KB of input, and not have another program
   still running.
2. **Queue.** At most `MAX_CONCURRENT_RUNS` programs (default 4) run at once. Others
   wait, up to 20 seconds, then get "The server is busy".
3. **Work folder.** Each run gets an empty folder. With the restricted account, these
   are fixed folders `C:\LabRunner\work\slot1…8`; otherwise a new temporary folder.
   It is emptied afterwards.
4. **Compile** (C with `gcc`, C++ with `g++`, Java with `javac`), with a 15-second
   limit. Errors are shown as "Compilation Error".
5. **Run** with the limits below. The program's input comes from the "Program input"
   box, written to a file and fed in as standard input.
6. **Watch.** The server checks the program every 0.05 s and stops it if it runs
   too long or prints too much. While waiting it lets other students' requests
   through, so one run never freezes the server.
7. **Result.** Output and errors are returned to the student, saved as the
   student's **last run** (cut to 4,000 characters for the teacher's panel), and
   shown on the teacher's dashboard.

### The limits

| Limit | Value | How it is enforced on Windows |
|---|---|---|
| Run time | 5 s (compile 15 s) | Server timer, plus a CPU-time limit on the Job Object |
| Memory | 256 MB (Java 512 MB, compilers 1 GB) | Job Object memory limit |
| Processes | 1 (compilers 16) | Job Object process limit: `subprocess`, `os.system` and the like fail |
| Output | 64 KB kept; stopped above 256 KB | Server checks the output file size |
| Environment | clean | Started with a minimal set of environment variables, so `DATABASE_URL` and `SECRET_KEY` are not visible |
| Cleanup | everything | Job Object "kill on close": when the run ends, every process in it is killed |

A **Job Object** is a Windows feature that puts a group of processes in a box with
limits. `sandbox_win.py` creates the box, starts the program **suspended** (frozen),
puts it in the box, and only then lets it start, so it can't escape before the
limits apply.

### The restricted account (`labrunner`)

The limits stop a program from doing too *much*, but it would still run as the same
Windows user as the server, and could read the project folder and `.env`.
`tools/setup_runner.ps1` fixes that:

- It creates a hidden local Windows account, `labrunner`, with a random password
  stored only in `.env`.
- It **denies** that account access to the project folder, so `.env` and the code
  can't be read, not even through a C `#include`.
- It copies Python to `C:\LabRunner\python`, where the account may run it but not
  change it.
- It adds **Windows Firewall** rules that block network access for that Python, the
  slot folders' programs and Java.

The server then starts every student program and compiler **as `labrunner`**
(Windows `CreateProcessWithLogonW`), inside the Job Object. If the account can't
sign in (for example after `.env` was overwritten with an old copy), running code
switches off with a clear message instead of retrying and locking the account.

---

## 6. Monitoring and anti-cheating

### What the student page watches

| Behaviour | How it is detected | Reported as |
|---|---|---|
| Copy or cut | Browser `copy` / `cut` events (blocked) | `copy_attempt` |
| Paste | Browser `paste` event (blocked) | `paste_attempt` |
| Developer tools | F12, Ctrl+Shift+I/J/C, Ctrl+U (blocked) | `devtools_attempt` |
| Switching tab or window | The page becomes hidden or loses focus | `tab_switched` |
| Leaving fullscreen | The browser's `fullscreenchange` event | `warning_windowed` |

When one of these happens, the page shows the student a warning and sends
`status_update`. The server adds one to that student's counter for that kind
(`copy_attempts`, `tab_switches`, and so on) and to their total `warning_count`.
The server only accepts known names, and counts them **for the logged-in student**,
so a student can't add warnings to someone else.

**Fullscreen is required.** The workspace is covered until the student clicks "Enter
fullscreen". If they leave fullscreen, they get 5 seconds to return before being
logged out, and the teacher is told.

These checks run in the browser, so they deter rather than guarantee: a determined
student could use a second device. They don't capture the desktop screen.

### Similar code

Every teacher update includes the **five most similar pairs of programs** in the
class, scored 0–100 % with Python's `difflib.SequenceMatcher`. Comparing every pair
is slow (about 0.1 s for 20 students), so it runs at most every 15 seconds per
class, and pairs whose code hasn't changed reuse their earlier score.

### Online, idle and active

A student is **online** while their WebSocket is connected. The page reports
**idle** after a period without typing and **active** when they start again.

---

## 7. Announcements

1. The teacher writes a message and picks "Whole class" or one student.
2. The page sends `send_announcement`. The server checks the sender is a teacher,
   the message isn't empty, and the chosen student is in the teacher's class. It
   saves it in the `announcements` table (`student_id` empty means the whole class).
3. The server sends `announcement` to each student's room, or to just the one student.
4. The student sees a pop-up and clicks "Got it", which sends `announcement_seen`.
   It is stored once per student in `announcement_reads`.
5. The teacher's list shows **"Seen by N / M"** for each message.
6. A student who logs in later gets the messages they haven't seen yet (when they
   connect), but never private messages meant for someone else.

Messages are always shown as plain text, so HTML in a message can't change the page.

---

## 8. What the teacher and the admin can do

### Teacher (only for their own classroom)

| Action | How |
|---|---|
| Watch live code, status and warnings | `teacher_state` (section 4) |
| Inspect one student | Detail panel: counters, version history, full code, last run |
| Run a student's code | `POST /api/teacher/run_student_code`, same runner and limits |
| Verify a student | `teacher_action` {verify}; saved with the teacher's name and the time |
| Reset one student / the whole class | `POST /api/student/<id>/reset`, `POST /api/clear-all`: clears warning counters and verification; code is kept |
| Import students from CSV | `POST /api/students/import`; a student who already belongs to another class is refused |
| Export submissions | `POST /api/export/submissions`: a ZIP of the class's code files |
| Exam mode | `POST /api/exam-mode`: stored on/off per classroom (nothing acts on it yet) |
| Filter to students with warnings | In the page |

### Admin (on the server computer only)

Add, edit and remove teachers, classrooms and students; move students between
classes; change passwords. **Only the admin can delete** students or classrooms.

---

## 9. The database

```mermaid
erDiagram
    teachers ||--o{ classrooms : teaches
    classrooms ||--o{ students : contains
    students ||--|| sessions : "has one"
    sessions ||--o{ versions : "saved versions"
    classrooms ||--o{ announcements : "messages"
    students ||--o{ announcement_reads : "has seen"
    announcements ||--o{ announcement_reads : "seen by"
```

| Table | Holds |
|---|---|
| `teachers` | Username, bcrypt password hash, display name |
| `classrooms` | Name, **code** (what people type at login), teacher, exam-mode flag |
| `students` | Student ID, bcrypt hash, name, classroom, logged-in flag |
| `sessions` | One row per student: current code and language, status, online/offline, warning counters, verified (by whom, when), last run (input, output, errors, exit code) |
| `versions` | The version history: numbered copies of the code with time and reason |
| `announcements` | Messages; an empty `student_id` means the whole class |
| `announcement_reads` | Which student has seen which message |

`db_schema.py` lists every table and column. On every start, `init_db()` creates
anything missing with `CREATE TABLE IF NOT EXISTS` and
`ALTER TABLE … ADD COLUMN IF NOT EXISTS`, so an older database is upgraded
automatically and no data is lost.

The server keeps a **pool** of open database connections (`get_db()`) instead of
opening a new one for every query. That took a full dashboard refresh from 1.6 s to 0.015 s.

---

## 10. Security, layer by layer

| Threat | Protection |
|---|---|
| Stolen or guessed passwords | bcrypt hashes; no built-in default passwords; the app won't start with a weak `SECRET_KEY` |
| A student pretending to be someone else | Identity always comes from the signed session cookie, never from IDs the page sends (tested) |
| A teacher reaching another class | Every teacher route and event checks the teacher's own classroom (tested) |
| A student using teacher functions | Role checks on every route and live event (tested) |
| Admin page reached from a lab computer | Admin answers only on `127.0.0.1` |
| Harmful student programs | Time, memory, process and output limits; clean environment; Job Object; kill on close |
| Student programs reading secrets or using the network | `labrunner` account with no access to the project folder; firewall rules |
| HTML or script in messages | Shown as plain text |
| Secrets in git | `.env` is ignored by git; the database password can be rotated with `tools/rotate_db_password.py` |

---

## 11. Performance: how one server keeps up with 80 students

The server runs on **eventlet**: one Python process with many lightweight "green
threads", one per connection. They take turns. That is very efficient for hundreds
of mostly waiting connections, but it has one rule: **nothing may hold the CPU for
long**, because while one piece of work runs, everyone else waits.

The first 80-student load test broke that rule in four places, and the server fell
7 to 44 seconds behind. The fixes:

| Problem | Fix |
|---|---|
| Each password check (bcrypt, ~0.25 s) froze everyone | Runs in a real background thread (`eventlet.tpool`) |
| Each keystroke cost ~7 database queries and a file write | 1 query; files and versions only with snapshots |
| Each teacher update ran 2 queries per student | Versions for the whole class in one query |
| Each teacher update compared every pair of programs | At most every 15 s per class; unchanged pairs reused |
| Teacher updates on every change | At most one per second per class, with a final catch-up update |
| Waiting for a student program | Checks every 0.05 s and lets others run in between |

Result with 80 students typing, saving and running programs, and 4 teachers watching:
keystrokes confirmed in 6 ms (typical), teachers see typing within 0.14 s, programs
return in 0.15 s, and the server used 44 % CPU on average.

---

## 12. Tests

- **`tests/`** (54 tests, about 20 s): logins, permissions (including that a student
  can't change a classmate's code and a teacher can't see another class),
  announcements, and the code runner (input, limits, the restricted account). They
  use the real database but only their own throwaway classrooms, which they delete
  afterwards.
- **`tests/load/run_load_test.py`**: starts a separate server, creates throwaway
  classes, and uses Node.js to simulate 80 browsers. It measures login, keystroke,
  teacher-update and run times, server CPU and memory, and errors. `--profile`
  shows where the server spends its time.

---

## 13. A whole lab session, start to finish

1. **Before the lab:** the server computer starts PostgreSQL and `python app.py`. The
   server prints its address, for example `http://192.168.1.10:5001`.
2. **The teacher** opens that address, logs in with the classroom code, and the
   dashboard connects (`register_teacher`) and shows the class, everyone offline.
3. **Students** log in. Each workspace asks for fullscreen, connects
   (`register_student`), and the student's card on the teacher's screen turns
   **online**.
4. **Students type.** Every keystroke is saved (`code_update`); the teacher's cards
   update about once a second. Pausing for 4 seconds saves a version.
5. **A student presses Run** with some input. The program compiles and runs inside
   the sandbox; the output appears for the student, and the teacher's detail panel
   shows that student's last run.
6. **A student switches tabs.** They see a warning; their "Tab switches" counter on
   the teacher's card goes up, and they appear under "Warnings only".
7. **Two students have nearly the same code.** The pair shows up in the similarity
   report.
8. **The teacher sends an announcement.** It pops up on every student's screen;
   the teacher watches "Seen by" climb.
9. **The teacher checks and verifies** finished students. Their cards move to
   "Verified Students".
10. **At the end** the teacher exports all submissions as a ZIP and logs out;
    students log out or close the browser and go offline.

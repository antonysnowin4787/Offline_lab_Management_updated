# PROJECT HANDOVER — Offline Lab Management System

> **Historical document.** This is the audit written when the repository was handed over, before the work recorded in the commit history. Most of the bugs and security issues it lists have since been fixed and are covered by automated tests. For the current state, see the [README](../README.md).


> **Audit basis:** static code inspection only. Nothing was executed, so no feature is marked WORKING.
> **Inspected:** `app.py`, `templates/student.html`, `templates/teacher.html`, `README.md`, `requirements.txt`, `setup_db.py`, `static/lib/package.json`, folder listing.
> **NOT inspected (open items):** `.env` (deliberately skipped, secrets), `templates/login.html`, `templates/student_portal.html`, `templates/admin.html`, `templates/monitoring.html`, `reset_passwords.py`, `.gitignore`, `.git` history, `static/lib/node_modules` contents (only confirmed `socket.io.min.js` and `monaco-editor` exist).
> No application code was modified.

---

## 1. Project overview

A web-based lab management system for a school or college programming lab. One **server PC** hosts the app. Every other lab PC opens it in a browser using the server's local IP address. No internet is needed.

### Final goal (confirmed by the owner)

> **An offline lab management system that lets teachers interact with the students of the lab from their own place (their own desk or PC), without walking around the lab.**

In practical terms, from one seat the teacher should be able to:

| Teacher need | Meaning in this system | Current state |
|---|---|---|
| **See** what every student is doing | Live view of each student's code, online/offline state, activity, warnings | Code and status: implemented. Run output: **missing** |
| **Check** student work | Re-run a student's code on the server, compare with expected output, mark as verified | Partly implemented (run + verify flag) |
| **Tell** students things | Instructions to everyone, a message to one student | **Not implemented** |
| **Control** the session | Lock or unlock a student, exam mode, restrict cheating | Implemented (lock, exam flag, warnings); exam mode is mostly cosmetic |
| **Collect** work | Export submissions as ZIP, version history | Implemented (ZIP export route exists; no UI button found) |
| **Spot copying** | Similarity report between students' code | Implemented (text similarity, top 5 pairs) |

Monitoring scope is **inside the app/browser** (code, output, tab switches, fullscreen exits). **Full desktop screen monitoring is not required** and is not implemented.

---

## 2. Reconstructed requirements

**Confirmed** (stated by the owner):
- R1 Central server; other PCs connect by local IP; works offline; browser-only clients.
- R2 Student: login, write and run C, Java, Python, see output in browser, copy-paste restricted or detected, dev-tools use detected.
- R3 Teacher: separate login, live code and output monitoring, verify outputs, send instructions, broadcast to all, private message to one student.
- R4 Goal: teachers manage and interact with the lab from their own place.

**Observed in the code but not in the requirements** (treat as assumptions until confirmed):
- A1 C++ support. A2 Admin role and admin panel (server machine only). A3 Classrooms with codes (A2, B4). A4 Exam mode. A5 Code versioning. A6 Similarity check. A7 CSV import and ZIP export. A8 Max 2 teachers per classroom.

---

## 3. Actual folder structure

```
Lab-monitoring-System-Latest/
├── .env                 secrets (not read)
├── .git/                history present (not read)
├── .gitattributes, .gitignore
├── app.py               ~82 KB; the whole backend (routes, sockets, DB, code execution, admin)
├── setup_db.py          inserts sample teachers, classrooms, students (does NOT create tables)
├── reset_passwords.py   password reset helper (not read)
├── requirements.txt     Flask, Flask-SocketIO, python-socketio, psycopg2-binary,
│                        python-dotenv, bcrypt, gunicorn, eventlet, psutil
├── README.md            existing setup guide
├── static/lib/          package.json, package-lock.json, node_modules/
│                        (socket.io-client, monaco-editor, marked, dompurify, ...)
└── templates/
    ├── login.html           (not read)
    ├── student_portal.html  (not read) workspace/language chooser
    ├── student.html         editor, run, anti-cheat, socket client
    ├── teacher.html         teacher dashboard
    ├── monitoring.html      (not read) server/system stats page
    └── admin.html           (not read) admin panel
```

No tests, no migrations folder, no docs besides README.

---

## 4. Technical architecture

- **Backend:** single-file Flask 3 app (`app.py`) with Flask-SocketIO (`async_mode="eventlet"`), served by `socketio.run(..., host="0.0.0.0", port=FLASK_PORT or 5001)`.
- **Database:** PostgreSQL via raw `psycopg2` (a new connection per call, no pool, no ORM). Tables: `teachers`, `classrooms`, `students`, `sessions`, `versions`.
- **Files:** each student's current code and snapshots are also written to `~/lab_submissions/student_<id>/`.
- **Frontend:** server-rendered Jinja templates with large inline JS. Socket.IO client from `static/lib/node_modules`. Monaco editor loaded from **unpkg CDN** (breaks offline; textarea fallback after 10 s).
- **Auth:** Flask cookie sessions (`role` = student/teacher), bcrypt password hashes, separate hardcoded admin login restricted to `127.0.0.1`.
- **Realtime:** Socket.IO events: `register_student`, `register_teacher`, `code_update`, `status_update`, `teacher_action`; server emits `student_state`, `teacher_state`, `lock_control`, `teacher_assigned`, `server_error`.

---

## 5. Important modules (all inside `app.py`)

| Area | Functions / routes | What it does |
|---|---|---|
| Config | env load, `SECRET_KEY`, `DATABASE_URL` | Falls back to hardcoded defaults if env missing |
| DB init | `ensure_storage()` | Creates tables, default teacher `teacher`. Called **only** under `__main__` |
| Execution | `execute_code`, `set_resource_limits` | Runs Python, C, C++, Java via `subprocess` in a temp dir, 5 s run / 10 s compile timeouts; rlimits on Unix only |
| Student auth | `/login/student` | ID + password + classroom code, duplicate-login check using `is_logged_in` |
| Teacher auth | `/login/teacher` | Username + password + classroom code, in-memory `active_teachers` (max 2/classroom) |
| Student pages | `/student/portal`, `/student/workspace`, `/run` | Workspace chooser, editor page, run code |
| Teacher APIs | `/api/classrooms`, `/api/classroom/<id>/students`, `/api/student/<id>/code`, `/api/teacher/run_student_code`, `/api/exam-mode`, `/api/students/import`, `/api/export/submissions`, `/api/clear-all`, `/api/teachers` | Dashboard data, run student code, CSV import, ZIP export |
| Monitoring | `/monitoring`, `/api/monitoring/stats`, `/api/monitoring/activity` | System and DB stats (psutil optional) |
| Realtime | `on_code_update`, `on_status_update`, `on_teacher_action`, `broadcast_teacher_state` | Persist code, count warnings (3 = lock), push state to teachers (1 s throttle per classroom) |
| Analysis | `similarity_report` | `SequenceMatcher` over normalised code, top 5 pairs |
| Admin | `/admin/*` | CRUD teachers, classrooms, students, passwords; localhost only |

---

## 6. Feature verification table

Legend: WORKING, PARTIALLY WORKING, NOT TESTED, BROKEN, NOT IMPLEMENTED. **No feature is WORKING because nothing was run.** "NOT TESTED" means the code looks complete.

| # | Feature | Status | Where | How it works / limits | Evidence |
|---|---|---|---|---|---|
| 1 | Server on LAN by IP | NOT TESTED | `app.py` bottom | Binds `0.0.0.0`. `get_local_ip()` needs a default route, else prints `127.0.0.1`. Firewall rule needed | Static |
| 2 | Offline operation | PARTIALLY WORKING | `student.html` | Socket.IO local; Monaco from `unpkg.com` fails offline, textarea fallback after 10 s. Local `monaco-editor` exists but unused | Static |
| 3 | Student login | NOT TESTED | `/login/student` | Uses columns `is_logged_in`, `online_status` that `ensure_storage()` does not create | Static; schema mismatch |
| 4 | Run Python / C / Java (+C++) | NOT TESTED | `execute_code` | No stdin: `input()`/`scanf` programs fail. Needs gcc, g++, JDK on server | Static |
| 5 | Output in browser | NOT TESTED | `/run`, `student.html` | JSON stdout/stderr rendered in terminal panel | Static |
| 6 | Copy / paste restriction | PARTIALLY WORKING | `student.html` | `copy/cut/paste` events cancelled and logged; client-side only, bypassable | Static |
| 7 | Dev-tools detection | PARTIALLY WORKING | `student.html` | Only F12/Ctrl+U/I keys, skipped while the editor is focused; no real open-detection | Static |
| 8 | Tab-switch / fullscreen-exit warnings | NOT TESTED | `student.html` | `visibilitychange`, `fullscreenchange` emit warnings; 3 warnings auto-lock server-side | Static |
| 9 | Teacher login | NOT TESTED | `/login/teacher` | Error path has a bug (see B3) | Static |
| 10 | Live code monitoring | NOT TESTED | `code_update` to `teacher_state` | Event-driven push, but 1 s throttle drops (not delays) updates; full state rebuilt each time | Static |
| 11 | Live output monitoring | NOT IMPLEMENTED | | Student run output never leaves the student's browser | No emit of output |
| 12 | Verify student output | PARTIALLY WORKING | `/api/teacher/run_student_code`, `teacher_action` | Re-runs code on server; "verify" is just a flag plus snapshot; no expected-output comparison | Static |
| 13 | Lock / unlock student | NOT TESTED | `teacher_action` | Teacher button sets state; anyone on the socket can also send it (S2) | Static |
| 14 | Instructions to students | NOT IMPLEMENTED | | No event, route or UI | Not found |
| 15 | Broadcast message | NOT IMPLEMENTED | | Same | Not found |
| 16 | Private message | NOT IMPLEMENTED | | Same | Not found |
| 17 | Student disconnect handling | NOT TESTED | `handle_disconnect` | Marks offline, clears `is_logged_in` | Static |
| 18 | Reset / delete student (teacher UI) | BROKEN | `teacher.html` | Calls `/api/student/<id>/reset` and `/delete`, which do not exist | Route search |
| 19 | Exam mode | PARTIALLY WORKING | `/api/exam-mode` | Writes DB flags; students are not shown it and login is not blocked by it | Static |
| 20 | Similarity watch | NOT TESTED | `similarity_report` | Plain text ratio; trivially defeated by renaming variables | Static |
| 21 | CSV import / ZIP export | NOT TESTED | API routes | Import has no classroom ownership check; export has no teacher UI button seen | Static |
| 22 | Admin panel | NOT TESTED | `/admin*` | Localhost only; template not read | Static |
| 23 | Tests | NOT IMPLEMENTED | | No test files | Folder listing |

---

## 7. Confirmed bugs and suspected issues

### Confirmed by code reading

| ID | Issue | File | Expected / actual | Fix |
|---|---|---|---|---|
| B1 | Teacher "Reset Session" and "Delete Student" call non-existent routes | `teacher.html` vs `app.py` | Should reset/delete; gets 404 | Add the two routes with classroom ownership checks, or remove buttons |
| B2 | Schema mismatch: `students.is_logged_in`, `sessions.online_status` (and `classrooms.teacher_id` in `delete_classroom`) are used but never created | `ensure_storage()` | Fresh DB should work; student login and dashboards fail | Add columns to `CREATE TABLE` plus a migration step |
| B3 | `return redirect(url_for("index"))[1]` | `/login/teacher` except block | Should redirect; raises TypeError | Remove `[1]` |
| B4 | Setup order: `setup_db.py` inserts rows but tables are created only when `app.py` runs | README, `setup_db.py` | README order fails on a fresh DB | Move table creation into a shared `init_db()` that `setup_db.py` also calls |
| B5 | `ensure_storage()` only runs under `__main__`, so gunicorn never creates tables | `app.py` | | Call it at startup in `create_app()` |
| B6 | `cursor.lastrowid` used with psycopg2 | `/api/teachers` POST | Should return new id; returns 0/None | Use `INSERT ... RETURNING id` |
| B7 | Duplicate route `/api/student/<id>/classroom` defined twice; second is dead code and the first has stricter checks | `app.py` | | Remove one |
| B8 | Stale credentials in `/test` page and startup banner (`teach123`) vs real defaults | `app.py` | | Remove hints |
| B9 | Admin "add teacher" never sets `is_admin`; `FLASK_ENV` in README is unused | | | Cosmetic |
| B10 | `sessions.status` updates `tab_switch_attempt` and `logging_out` are not in the "cheating" set, so they never count | `on_status_update` | | Decide intended behaviour |

### Suspected (need runtime confirmation)

- **S-run:** `eventlet.monkey_patch()` is not called, so blocking `subprocess.run` (up to ~15 s for Java) may freeze every student's live connection.
- **S-throttle:** teacher view can stay stale after the last keystroke because throttled broadcasts are dropped.
- **S-time:** login uses a manual 5h30 offset hack for naive local timestamps, so duplicate-login logic is fragile across machines and timezones.
- **S-tmp:** a timed-out run skips `rmtree`, leaking temp folders.
- **S-N+1:** `teacher_payload` runs a DB query per student on every update, with a new DB connection per call, so it will not scale to a full lab.

### Missing functionality

Messaging (instruction, broadcast, private), live output to teacher, stdin/input support, expected-output checking, student-side notification area, tests, logging beyond `print`.

### Usability

Heavy page animations delay UI by about 1.5 s; large inline JS with no build step; student shown "Fullscreen" requirement but no way to see teacher messages.

---

## 8. Security and reliability audit

| ID | Finding | Severity | Detail |
|---|---|---|---|
| SEC1 | **Unsandboxed code execution** | Critical | Student code runs as the server's OS user. It can read `.env` (DB password, secret key), read other students' files in `~/lab_submissions`, delete files, spawn processes, use the network, and (Python) import anything. `tkinter`/`turtle` check is a substring filter only |
| SEC2 | **WebSocket events lack authentication** | Critical | `teacher_action`, `code_update`, `status_update`, `register_student` trust a `student_id` sent by the client. Any connected browser can lock/verify/overwrite any student. `register_teacher` joins the teacher room before checking the session |
| SEC3 | **Cross-classroom data exposure** | High | Broadcasts go to one global `teachers` room, so teachers of different classrooms may receive each other's students. `/api/student/<id>/code` has no classroom check |
| SEC4 | No resource limits on Windows | High | `resource` module is Unix-only; fork bombs and memory hogs are only bounded by a 5 s timeout, and only the direct child is killed |
| SEC5 | Weak defaults | High | Default passwords (`12345`, `admin123`), hardcoded admin hash built from `admin123`, fallback `SECRET_KEY`, fallback DB URL with a default password |
| SEC6 | `cors_allowed_origins="*"`, 100 MB socket buffer | Medium | Any page can open a socket; large payload abuse |
| SEC7 | No CSRF protection on state-changing POST/DELETE routes | Medium | Cookie `SameSite=Lax` partly mitigates |
| SEC8 | No login rate limiting | Medium | Passwords can be brute-forced over the LAN |
| SEC9 | `/api/clear-all` deletes **all** students and files, available to any teacher | High | No admin check, no classroom scope |
| SEC10 | `/api/teachers` etc. admin checks use session flag only | Low | Acceptable if sessions are trusted |
| SEC11 | Anti-cheat is client-side | Medium | Copy-paste block and dev-tools key detection are bypassable (disable JS, other browser, devtools opened from menu). Treat as a deterrent, not enforcement |
| SEC12 | Cookie not `Secure` | Low | Fine on a plain-HTTP LAN; note traffic is unencrypted |
| REL1 | Single process, no restart supervision, all state in DB plus in-memory `active_teachers` | Medium | Crash loses teacher slot tracking; README admits sessions are lost |
| REL2 | No logging framework, errors swallowed by bare `except:` in many helpers | Medium | Failures return empty data silently |

---

## 9. Data flow diagrams

### 9.1 Overall architecture

```mermaid
flowchart LR
  subgraph LAB[Lab network - no internet]
    S1[Student browser] -- HTTP + WebSocket --> SRV
    S2[Student browser] -- HTTP + WebSocket --> SRV
    T[Teacher browser at teacher's desk] -- HTTP + WebSocket --> SRV
    SRV[Server PC: Flask + Socket.IO app.py]
  end
  SRV --> DB[(PostgreSQL)]
  SRV --> FS[(~/lab_submissions files)]
  SRV --> EX[subprocess: python / gcc / g++ / javac+java]
```

### 9.2 Student login and run

```mermaid
sequenceDiagram
  participant S as Student browser
  participant A as app.py
  participant D as PostgreSQL
  S->>A: POST /login/student (id, password, classroom code)
  A->>D: check student, bcrypt, classroom, is_logged_in
  A-->>S: session cookie, redirect /student/portal
  S->>A: WebSocket register_student
  S->>A: code_update (every edit)
  A->>D: save code, status
  S->>A: POST /run (language, code)
  A->>A: execute_code in temp dir
  A-->>S: stdout / stderr JSON
```

### 9.3 Live monitoring

```mermaid
sequenceDiagram
  participant S as Student
  participant A as app.py
  participant T as Teacher
  S->>A: code_update / status_update
  A->>A: broadcast_teacher_state (1 s throttle)
  A-->>T: teacher_state (all students, code, versions, alerts, similarity)
  T->>A: teacher_action (lock / unlock / verify)
  A-->>S: lock_control
  A-->>T: teacher_state
```

### 9.4 Planned messaging flow (NOT implemented)

```mermaid
sequenceDiagram
  participant T as Teacher
  participant A as app.py
  participant S as Student(s)
  T->>A: send_message {scope: classroom | student, text, type: instruction | chat}
  A->>A: verify socket belongs to teacher of that classroom
  A-->>S: teacher_message (room classroom_<id> or student room)
  S-->>A: message_ack (optional)
  A-->>T: delivery status
```

---

## 10. Setup and execution (from README and `requirements.txt`; not run)

**Software:** Python 3.10+, PostgreSQL, gcc/g++ (C, C++), JDK (Java), Node only if re-installing `static/lib` packages.

**Install:** `pip install -r requirements.txt` (README adds `--break-system-packages` on Linux if needed).

**Database:** create a PostgreSQL user and a database named `lab_monitor` (choose your own password; do not reuse the README default).

**Environment variables (names only):** `SECRET_KEY`, `DATABASE_URL`, `FLASK_PORT` (README also lists `FLASK_ENV`, unused by code).

**Start (corrected order, see B4):**
1. `python app.py` once, to create tables, then stop it.
2. `python setup_db.py` for sample users.
3. `python app.py` again.

**Connect:** server shows its IP; other PCs open `http://<server-ip>:5001`. Admin: `http://127.0.0.1:5001/admin/login` on the server only. Allow the port in the Windows firewall.

**Offline:** to make the editor load offline, serve the already-installed `monaco-editor` from `static/lib/node_modules` instead of unpkg (not done yet).

---

## 11. Current development status

Roughly: the **student workspace and live code monitoring skeleton work in design**; **teacher-to-student communication, output sharing and real isolation are missing**. The project is a solid initial prototype but **not ready for real lab use** until Priority 1 and the schema fixes are done. The monolithic structure is workable; a rewrite is not justified. Refactoring `app.py` into modules would help later.

---

## 12. Prioritised roadmap

**Priority 1: blockers and critical security**
1. Fix schema (B2, B4, B5) and add a simple migration approach.
2. Authenticate every Socket.IO event: derive `student_id` / role / classroom from the server session, never from the payload (SEC2, SEC3).
3. Isolate code execution (SEC1, SEC4): minimum viable = run as a low-privilege OS user, cleared environment, no access to project/home folders, process-tree kill on timeout; better = containers or a sandbox such as nsjail/firejail on Linux.
4. Remove default credentials and fallback secrets; force change on first login.

**Priority 2: broken or incomplete core**
5. Implement **teacher-to-student messaging** (instruction, broadcast, private) with a student-side message panel and acknowledgement.
6. Share run output with the teacher (emit a `run_result` event to the classroom's teachers).
7. Add missing `/reset` and `/delete` routes or remove the buttons (B1); fix B3, B6, B7.
8. Scope `teacher_state` broadcasts to `classroom_<id>` rooms.

**Priority 3: core improvements**
9. stdin support (an input box or pre-supplied input) for C, Java and Python.
10. Expected-output checking for "verify".
11. Call `eventlet.monkey_patch()` and run code in a worker pool so runs do not freeze the app.
12. Serve Monaco locally for true offline operation.
13. Debounce or queue broadcasts instead of dropping them; send diffs, not full state.

**Priority 4: usability and maintainability**
14. Split `app.py` into blueprints and modules; add connection pooling and logging.
15. Remove animation delays; add tests (auth, role separation, execution limits).
16. Rate-limit logins; CSRF tokens.

**Priority 5: optional**
17. Raise-hand and help requests; student questions to teacher.
18. Session start/stop schedule, attendance report.
19. Optional thumbnail or full screen view if the owner later wants it.
20. Light plagiarism improvements (token-based similarity).

---

## 13. Open questions

1. Which OS runs the server (Windows or Linux)? It decides sandbox options (rlimits are Unix-only).
2. How many students per lab and how many labs run at once? Drives performance work.
3. Should students be able to reply to teacher messages, or is it one-way?
4. Should messages be stored (history) or ephemeral?
5. Is the admin role required, and should admin and teacher stay separate?
6. Is C++ officially in scope?
7. Should exam mode block logins and hide features, or only mark state?
8. Does the existing PostgreSQL database already have the missing columns (was it altered by hand)?
9. What do `login.html`, `student_portal.html`, `admin.html`, `monitoring.html`, and `reset_passwords.py` contain? Not yet inspected.
10. Is `node_modules` intended to be committed (check `.gitignore`)?

---

# START HERE — INSTRUCTIONS FOR THE NEXT AI CODING ASSISTANT

**What the project is:** an offline, browser-based programming-lab system. A server PC runs `app.py` (Flask + Socket.IO + PostgreSQL). Students and teachers open it by the server's LAN IP. The **end goal** is that a teacher can run the whole lab **from her own seat**: watch every student's work live, check and verify it, instruct or message everyone or one student, and lock or unlock students, all without leaving her desk and without internet.

**Current state:** student login, editor, code execution (Python, C, C++, Java), anti-cheat warnings, live teacher dashboard, lock/verify, versioning and admin panel exist in code but are **untested**. **Messaging does not exist.** Run output is not shown to the teacher. Several buttons call missing routes. The DB schema in code does not match the queries.

**Most important issues (in order):**
1. Schema mismatch and setup order (B2, B4, B5).
2. Unauthenticated Socket.IO events and cross-classroom broadcasts (SEC2, SEC3).
3. Unsandboxed code execution (SEC1, SEC4).
4. Missing teacher messaging (the core of the end goal).
5. Teacher UI buttons that 404 (B1).

**Inspect first:** `app.py` (sections: `ensure_storage`, `execute_code`, socket handlers `register_teacher`, `code_update`, `status_update`, `teacher_action`, `broadcast_teacher_state`), then `templates/teacher.html` (socket code at the bottom), `templates/student.html` (socket + anti-cheat block). Then read the not-yet-inspected files listed at the top of this document.

**Work on next, after the owner approves:**
1. Ask the open questions in section 13.
2. Fix Priority 1 items, verifying each by running the app.
3. Add messaging: `classroom_<id>` Socket.IO rooms, a `send_message` event validated against the teacher's session classroom, a `teacher_message` event shown in a student-side panel, and a message composer on `teacher.html`.
4. Add `run_result` events so the teacher sees student output live.
5. Add tests as you go.

**Rules carried over from the owner:** do not rewrite the architecture without strong evidence, do not expose secrets, do not modify code before presenting the plan and getting approval, and keep monitoring scoped to the browser app (no desktop screen capture unless the owner asks).

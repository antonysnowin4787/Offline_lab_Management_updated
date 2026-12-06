import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import os
import socket
import bcrypt
# Track active teachers per classroom {classroom_id: set of teacher_ids}
active_teachers = {}
try:
    import resource
    HAS_RESOURCE = True
except ImportError:
    HAS_RESOURCE = False  # Windows doesn't have this module

from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from functools import wraps
from pathlib import Path
from contextlib import contextmanager
import time
from dotenv import load_dotenv
from db_schema import init_db, VIOLATION_COLUMNS, COUNTER_COLUMNS

# Log messages contain emoji. When output goes to a file or another program,
# Windows uses an old encoding that cannot show them and the app would crash.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Load environment variables from .env file
load_dotenv()

# Try to import psutil for system monitoring
try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

from flask import Flask, jsonify, redirect, render_template,render_template_string,request, session, url_for, abort, make_response, g
from flask_socketio import SocketIO, emit, join_room, disconnect
from werkzeug.security import generate_password_hash, check_password_hash   

# ============ SECURITY: Load secrets from .env ============
# No built-in fallbacks: a default secret or password in public code is no secret.
SECRET_KEY = os.getenv('SECRET_KEY', '')
DATABASE_URL = os.getenv('DATABASE_URL', '')
if len(SECRET_KEY) < 32 or SECRET_KEY.startswith('CHANGE-THIS'):
    sys.exit("❌ SECRET_KEY is missing or too short in .env (see README, 'Generate a secret key').")
if not DATABASE_URL:
    sys.exit("❌ DATABASE_URL is missing in .env (see README, 'Create a .env file').")
if 'labpass123' in DATABASE_URL:
    print("⚠️  WARNING: the database password is the old public default 'labpass123'. "
          "Run: python tools/rotate_db_password.py")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SUBMISSIONS_DIR = Path.home() / "lab_submissions"
TEMPLATE_DIR = BASE_DIR / "templates"

SUPPORTED_LANGUAGES = {
    "python": {"extension": "py", "label": "Python 3"},
    "c": {"extension": "c", "label": "C"},
    "cpp": {"extension": "cpp", "label": "C++"},
    "java": {"extension": "java", "label": "Java"},
}

def teacher_room(classroom_id):
    """Socket.IO room for the teachers of one classroom (keeps classes apart)."""
    return f"teachers_{classroom_id}"

# ============ SECURITY: Default teacher with hashed password ============
DEFAULT_TEACHER_USERNAME = "teacher"
DEFAULT_TEACHER_PASSWORD_HASH = None
DEFAULT_TEACHER_DISPLAY_NAME = "Lab Instructor"

db_lock = threading.Lock()

app = Flask(__name__, template_folder=str(TEMPLATE_DIR))

# ============ SECURITY: Secure session configuration ============
app.config["SECRET_KEY"] = SECRET_KEY
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SESSION_COOKIE_SECURE'] = False  # Set True if using HTTPS
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=8)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True
app.config['SESSION_COOKIE_NAME'] = 'lab_monitor_session'

# ============ SECURITY: Use eventlet for production scaling ============
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="eventlet",
                   max_http_buffer_size=1e8, ping_timeout=60, ping_interval=25)

# ============ Get Local Network IP ============
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

# ============ Datetime Serialization Helper ============
def serialize_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)

# ============ SECURITY: Password Hashing Functions ============
def _in_thread(fn, *args):
    """Run a slow CPU call (bcrypt takes ~0.25 s) in a real thread.

    The server handles everyone on one event loop; without this, every login
    froze all other students and teachers until the password check finished.
    """
    try:
        from eventlet import tpool
    except ImportError:
        return fn(*args)
    return tpool.execute(fn, *args)

def hash_password(password):
    """Hash password using bcrypt"""
    return _in_thread(bcrypt.hashpw, password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password, password_hash):
    """Verify password against bcrypt hash"""
    try:
        return _in_thread(bcrypt.checkpw, password.encode('utf-8'), password_hash.encode('utf-8'))
    except Exception:
        return False

# ============ Error Handlers ============
@app.errorhandler(404)
def not_found_error(error):
    return render_template_string("""
        <!DOCTYPE html><html><head><title>404</title>
        <style>body{font-family:sans-serif;text-align:center;padding:50px;background:#f5f5f5;}
        h1{color:#333;} a{color:#007bff;}</style></head>
        <body><h1>404 - Page Not Found</h1><p>The page you are looking for does not exist.</p>
        <a href="/">Go Home</a></body></html>
    """), 404

@app.errorhandler(500)
def internal_error(error):
    return render_template_string("""
        <!DOCTYPE html><html><head><title>500 Error</title>
        <style>body{font-family:sans-serif;text-align:center;padding:50px;background:#fff0f0;}
        h1{color:#d9534f;} a{color:#007bff;}</style></head>
        <body><h1>500 - Internal Server Error</h1><p>Something went wrong on the server.</p>
        <a href="/">Go Home</a></body></html>
    """), 500

@app.route("/test")
def test_route():
    local_ip = get_local_ip()
    return f"""
    <!DOCTYPE html>
    <html>
    <head><title>Server Test</title>
    <style>body{{font-family:sans-serif;padding:40px;background:#f0f4f8;}}
    .box{{background:white;padding:30px;border-radius:10px;box-shadow:0 2px 10px rgba(0,0,0,0.1);max-width:600px;margin:0 auto;}}
    h1{{color:#2d3748;}} .url{{background:#e2e8f0;padding:10px;border-radius:5px;margin:10px 0;font-family:monospace;}}
    .success{{color:#38a169;}} .error{{color:#e53e3e;}}</style></head>
    <body>
    <div class="box">
        <h1 class="success">✅ Server is Running!</h1>
        <p>The backend is working correctly. Try these URLs:</p>
        <div class="url">📍 http://127.0.0.1:5001</div>
        <div class="url">📍 http://{local_ip}:5001</div>
        <p><strong>Default Teacher Login:</strong> teacher / teach123</p>
        <p><strong>Student Login:</strong> Any ID (e.g., 101) / Any Password</p>
        <hr style="margin:20px 0;border:none;border-top:1px solid #e2e8f0;">
        <a href="/" style="display:inline-block;background:#4299e1;color:white;padding:10px 20px;text-decoration:none;border-radius:5px;">Go to Login Page</a>
    </div>
    </body>
    </html>
    """

# ============ PostgreSQL Database Functions ============
def get_db_connection():
    import psycopg2
    try:
        conn = psycopg2.connect(DATABASE_URL)
        return conn
    except Exception as e:
        print(f"❌ Database Connection Failed: {e}")
        raise

# Reuse connections instead of opening a new one for every query: opening
# one takes ~35 ms, and a single dashboard refresh used to open 40+.
DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "20"))
_db_pool = None
_db_pool_pid = None

def _get_pool():
    global _db_pool, _db_pool_pid
    # Created per process (gunicorn workers fork after import)
    if _db_pool is None or _db_pool_pid != os.getpid():
        from psycopg2 import pool
        _db_pool = pool.ThreadedConnectionPool(1, DB_POOL_MAX, DATABASE_URL)
        _db_pool_pid = os.getpid()
    return _db_pool

@contextmanager
def get_db():
    from psycopg2 import pool as pg_pool
    db_pool, conn, pooled = None, None, True
    try:
        db_pool = _get_pool()
        conn = db_pool.getconn()
    except pg_pool.PoolError:
        conn, pooled = get_db_connection(), False   # pool is full: use a one-off connection
    except Exception as e:
        print(f"❌ Database Connection Failed: {e}")
        raise
    try:
        yield conn
    finally:
        if not pooled:
            conn.close()
        else:
            broken = bool(conn.closed)
            if not broken:
                try:
                    conn.rollback()   # drop anything the caller did not commit
                except Exception:
                    broken = True
            db_pool.putconn(conn, close=broken)

def ensure_storage():
    SUBMISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    
    if not TEMPLATE_DIR.exists():
        print(f"⚠️  WARNING: Templates folder not found at {TEMPLATE_DIR}")
        print(f"   Creating templates folder now...")
        TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    
    try:
        with get_db() as conn:
            # Create / upgrade all tables, columns and indexes (see db_schema.py)
            init_db(conn)
            # No accounts are created here: add them with reset_passwords.py,
            # setup_db.py or the Admin page.
            print("✅ Database tables initialized successfully.")
    except Exception as e:
        print(f"❌ Database Initialization Failed: {e}")
        print("   Make sure PostgreSQL is running!")

# ============ Helper Functions ============
def default_code(language):
    samples = {
        "python": "print('Start coding here')\n",
        "c": "#include <stdio.h>\n\nint main(void) {\n    printf(\"Start coding here\\n\");\n    return 0;\n}\n",
        "cpp": "#include <iostream>\nusing namespace std;\n\nint main() {\n    cout << \"Start coding here\" << endl;\n    return 0;\n}\n",
        "java": "public class Main {\n    public static void main(String[] args) {\n        System.out.println(\"Start coding here\");\n    }\n}\n",
    }
    return samples.get(language, "")

def main_filename(language):
    extension = SUPPORTED_LANGUAGES.get(language, SUPPORTED_LANGUAGES["python"])["extension"]
    return "Main.java" if language == "java" else f"main.{extension}"

def student_dir(student_id):
    return SUBMISSIONS_DIR / f"student_{student_id}"

def save_current_code(student_id, language, code):
    student_dir(student_id).mkdir(parents=True, exist_ok=True)
    path = student_dir(student_id) / main_filename(language)
    path.write_text(code, encoding="utf-8")
    return path.name

def sanitize_student_id(student_id):
    return re.sub(r"[^A-Za-z0-9_-]", "", (student_id or "").strip())

def normalize_code(value):
    return "\n".join(line.rstrip() for line in value.splitlines()).strip()

def serialize_student(student_id, session_data, student_data=None, versions=None):
    return {
        "student_id": student_id,
        "name": student_data.get("name", f"Student {student_id}") if student_data else f"Student {student_id}",
        "status": session_data.get("status", "idle"),
        "online_status": session_data.get("online_status", "offline"),
        "language": session_data.get("language", "python"),
        "code": session_data.get("code", ""),
        "verified": session_data.get("verified", False),
        "verified_at": serialize_datetime(session_data.get("verified_at")),
        "verified_by": session_data.get("verified_by"),
        "last_active": serialize_datetime(session_data.get("last_active")),
        "last_saved": serialize_datetime(session_data.get("last_saved")),
        "warning_count": session_data.get("warning_count", 0),
        # Per-type counts: tab_switches, copy_attempts, paste_attempts, ...
        **{col: session_data.get(col) or 0 for col in COUNTER_COLUMNS},
        "versions": get_student_versions(student_id, 20) if versions is None else versions,
        "current_file": session_data.get("current_file"),
        "classroom_id": student_data.get("classroom_id") if student_data else None,
        "last_run": last_run_payload(session_data),
    }


# How much of a run's input/output the teacher dashboard gets (it is resent
# with every live update, so keep it small; the student sees the full output).
TEACHER_RUN_CHARS = 4000

def _clip(text):
    text = text or ""
    return text if len(text) <= TEACHER_RUN_CHARS else text[:TEACHER_RUN_CHARS] + "\n… (cut off)"

def last_run_payload(data):
    if data and "last_run" in data:          # roster rows already carry the payload
        return data["last_run"]
    if not data or not data.get("last_run_at"):
        return None
    return {
        "at": serialize_datetime(data.get("last_run_at")),
        "exit_code": data.get("last_run_exit"),
        "stdin": data.get("last_run_stdin") or "",
        "stdout": data.get("last_run_stdout") or "",
        "stderr": data.get("last_run_stderr") or "",
    }

def get_or_create_session(student_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM sessions WHERE student_id = %s', (student_id,))
            row = cursor.fetchone()
            if row:
                columns = [desc[0] for desc in cursor.description]
                return dict(zip(columns, row))
            
            cursor.execute('''INSERT INTO sessions (student_id, status, language, code, current_file, last_active)
                VALUES (%s, %s, %s, %s, %s, %s)''', 
                (student_id, 'idle', 'python', default_code('python'), 
                 main_filename('python'), datetime.now(timezone.utc)))
            conn.commit()
            
            cursor.execute('SELECT * FROM sessions WHERE student_id = %s', (student_id,))
            row = cursor.fetchone()
            columns = [desc[0] for desc in cursor.description]
            return dict(zip(columns, row))
    except Exception as e:
        print(f"DB Error in get_or_create_session: {e}")
        return {"student_id": student_id, "code": "", "language": "python"}

def get_student_account(student_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM students WHERE student_id = %s', (student_id,))
            row = cursor.fetchone()
            if row:
                columns = [desc[0] for desc in cursor.description]
                return dict(zip(columns, row))
            return None
    except:
        return None

def get_teacher_account(username):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM teachers WHERE username = %s', (username,))
            row = cursor.fetchone()
            if row:
                columns = [desc[0] for desc in cursor.description]
                return dict(zip(columns, row))
            return None
    except:
        return None

# Columns shared by the teacher roster queries below
_ROSTER_SQL = '''SELECT s.student_id, s.name, s.classroom_id,
        sess.status, sess.language, sess.code,
        sess.verified, sess.verified_at, sess.verified_by,
        sess.last_active, sess.last_saved, sess.warning_count,
        sess.current_file, sess.online_status,
        sess.last_run_at, sess.last_run_exit, sess.last_run_stdin,
        sess.last_run_stdout, sess.last_run_stderr, ''' + ", ".join(
            f"sess.{col}" for col in COUNTER_COLUMNS) + '''
    FROM students s LEFT JOIN sessions sess ON s.student_id = sess.student_id'''

def _roster_rows(cursor):
    """Turn roster query rows into {student_id: student dict}."""
    columns = [desc[0] for desc in cursor.description]
    students = {}
    for row in cursor.fetchall():
        data = dict(zip(columns, row))
        students[data['student_id']] = {
            "student_id": data['student_id'], "name": data['name'],
            "status": data['status'] or 'idle',
            "online_status": data['online_status'] or 'offline',
            "language": data['language'] or 'python',
            "code": data['code'] or '',
            "verified": bool(data['verified']), "warning_count": data['warning_count'] or 0,
            "current_file": data['current_file'],
            "last_active": data['last_active'],
            "last_run": last_run_payload(data),
            **{col: data[col] or 0 for col in COUNTER_COLUMNS},
        }
    return students

def get_classroom_students(classroom_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(_ROSTER_SQL + ' WHERE s.classroom_id = %s', (classroom_id,))
            return _roster_rows(cursor)
    except Exception as e:
        print(f"Roster query error: {e}")
        return {}

def get_all_sessions(classroom_id=None):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            if classroom_id:
                cursor.execute(_ROSTER_SQL + ' WHERE s.classroom_id = %s', (classroom_id,))
            else:
                cursor.execute(_ROSTER_SQL)
            return _roster_rows(cursor)
    except Exception as e:
        print(f"Roster query error: {e}")
        return {}

def get_versions_for_students(student_ids, limit=5):
    """The latest versions of each student, in one query: {student_id: [version, ...]}."""
    result = {sid: [] for sid in student_ids}
    if not student_ids:
        return result
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''SELECT student_id, version, filename, saved_at, reason, language FROM (
                    SELECT s.student_id, v.version, v.filename, v.saved_at, v.reason, v.language,
                           ROW_NUMBER() OVER (PARTITION BY v.session_id ORDER BY v.saved_at DESC) AS n
                    FROM versions v JOIN sessions s ON v.session_id = s.id
                    WHERE s.student_id = ANY(%s)) latest
                WHERE n <= %s ORDER BY saved_at DESC''', (list(student_ids), limit))
            for sid, version, filename, saved_at, reason, language in cursor.fetchall():
                result.setdefault(sid, []).append({"version": version, "filename": filename,
                                                   "saved_at": serialize_datetime(saved_at),
                                                   "reason": reason, "language": language})
    except Exception as e:
        print(f"Error in get_versions_for_students: {e}")
    return result

def get_student_versions(student_id, limit=20):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''SELECT v.version, v.filename, v.saved_at, v.reason, v.language
                FROM versions v JOIN sessions s ON v.session_id = s.id
                WHERE s.student_id = %s ORDER BY v.saved_at DESC LIMIT %s''', (student_id, limit))
            versions = []
            for row in cursor.fetchall():
                columns = [desc[0] for desc in cursor.description]
                data = dict(zip(columns, row))
                data['saved_at'] = serialize_datetime(data.get('saved_at'))
                versions.append(data)
            return versions
    except Exception as e:
        print(f"Error in get_student_versions: {e}")
        return []

def save_student_version(student_id, language, code, reason="autosave"):
    normalized = normalize_code(code)
    if not normalized:
        print(f"⚠️  Empty code, not saving version for {student_id}")
        return None
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT id FROM sessions WHERE student_id = %s', (student_id,))
            session_row = cursor.fetchone()
            if not session_row:
                print(f"❌ No session found for student {student_id}")
                return None
            session_id = session_row[0]
            
            cursor.execute('SELECT COALESCE(MAX(version), 0) FROM versions WHERE session_id = %s', (session_id,))
            version_number = cursor.fetchone()[0] + 1
            
            ext = SUPPORTED_LANGUAGES.get(language, SUPPORTED_LANGUAGES["python"])["extension"]
            filename = f"v{version_number}.{ext}"
            
            student_dir(student_id).mkdir(parents=True, exist_ok=True)
            snapshot_path = student_dir(student_id) / filename
            snapshot_path.write_text(code, encoding="utf-8")
            
            cursor.execute('''INSERT INTO versions (session_id, version, filename, saved_at, reason, language, code)
                VALUES (%s, %s, %s, %s, %s, %s, %s)''', 
                (session_id, version_number, filename, datetime.now(timezone.utc), reason, language, code))
            conn.commit()
            print(f"✅ Saved version {version_number} for {student_id}")
            return version_number
    except Exception as e:
        print(f"❌ Error saving version for {student_id}: {e}")
        return None

SIMILARITY_INTERVAL = 15        # seconds between similarity checks per classroom
_similarity_cache = {}          # classroom -> (time, top pairs)
_pair_scores = {}               # (code, code) hashes -> score, while the code is unchanged

def similarity_report(students, classroom_id=None):
    """The five most similar pairs of programs in the class.

    Comparing every pair is slow (about 0.1 s for 20 students), so it runs at
    most every SIMILARITY_INTERVAL seconds per classroom, and pairs whose code
    has not changed are not compared again.
    """
    key = str(classroom_id) if classroom_id is not None else None
    cached = _similarity_cache.get(key) if key else None
    if cached and time.time() - cached[0] < SIMILARITY_INTERVAL:
        return cached[1]
    if len(_pair_scores) > 20000:
        _pair_scores.clear()
    codes = [(sid, normalize_code(data.get("code", "") or "")) for sid, data in students.items()]
    codes = [(sid, code, hash(code)) for sid, code in codes if code]
    pairs = []
    for i, (left_id, left, left_hash) in enumerate(codes):
        for right_id, right, right_hash in codes[i + 1:]:
            pair_key = (left_hash, right_hash)
            score = _pair_scores.get(pair_key)
            if score is None:
                score = round(SequenceMatcher(None, left, right).ratio() * 100, 1)
                _pair_scores[pair_key] = score
            pairs.append({"students": [left_id, right_id], "score": score})
        socketio.sleep(0)       # let other students' events through between rows
    pairs.sort(key=lambda x: x["score"], reverse=True)
    top = pairs[:5]
    if key:
        _similarity_cache[key] = (time.time(), top)
    return top

VIOLATION_LABELS = [("tab_switches", "Tab switches"), ("copy_attempts", "Copy"),
                    ("paste_attempts", "Paste"), ("devtools_attempts", "Dev tools"),
                    ("fullscreen_exits", "Left fullscreen")]

def teacher_payload(students, classroom_id=None):
    visible_students = {}
    versions = get_versions_for_students(list(students), 5)
    for student_id, student in students.items():
        visible_students[student_id] = serialize_student(student_id, student, student,
                                                         versions=versions.get(student_id, []))
    alerts = []
    for student_id, student in students.items():
        parts = [f"{label} {student.get(col) or 0}" for col, label in VIOLATION_LABELS
                 if student.get(col)]
        if parts:
            alerts.append({"student_id": student_id, "message": ", ".join(parts),
                          "timestamp": serialize_datetime(student.get("last_active"))})
    alerts.sort(key=lambda x: x.get("timestamp") or "", reverse=True)
    return {"students": visible_students, "similarities": similarity_report(students, classroom_id), 
            "alerts": alerts[:8], "generated_at": datetime.now(timezone.utc).isoformat()}


def get_student_classroom_id(student_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT classroom_id FROM students WHERE student_id = %s', (student_id,))
            row = cursor.fetchone()
            return row[0] if row else None
    except:
        return None

# ============ SECURITY: Per-classroom broadcast throttling ============
_last_broadcast_time = {}
BROADCAST_INTERVAL = 1.0
_broadcast_pending = set()

def broadcast_teacher_state(students=None, classroom_id=None):
    """Send the live roster to the classroom's teachers, at most once a second.

    An update that arrives inside the one-second window is sent when the window
    ends instead of being dropped, so the last change always reaches the teacher.
    """
    if not classroom_id:
        # No classroom given: refresh every classroom
        try:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute('SELECT id FROM classrooms')
                classroom_ids = [row[0] for row in cursor.fetchall()]
        except Exception:
            return
        for cid in classroom_ids:
            broadcast_teacher_state(classroom_id=cid)
        return

    key = str(classroom_id)
    wait = BROADCAST_INTERVAL - (time.time() - _last_broadcast_time.get(key, 0))
    if wait > 0:
        if key not in _broadcast_pending:
            _broadcast_pending.add(key)
            def send_later():
                socketio.sleep(wait)
                _broadcast_pending.discard(key)
                broadcast_teacher_state(classroom_id=classroom_id)
            socketio.start_background_task(send_later)
        return

    _last_broadcast_time[key] = time.time()
    try:
        if students is None:
            students = get_all_sessions(classroom_id)
        socketio.emit("teacher_state", teacher_payload(students, classroom_id), room=teacher_room(classroom_id))
    except Exception as e:
        print(f"Teacher broadcast failed: {e}")

# ============ SECURITY: Running student code with limits ============
# Student code runs as a separate process with:
#   - a clean environment (no DATABASE_URL, SECRET_KEY or other server settings)
#   - its own empty temp folder as the working and home directory
#   - a time limit, a memory limit and an output-size limit; the whole process
#     tree is killed when any is exceeded
#   - a cap on how many programs run at once, and one run at a time per student
# It still runs as the same OS user as the server, so it is not a full sandbox;
# for that, run the server under a low-privilege account or in a container.
RUN_TIMEOUT_SECONDS = 5
COMPILE_TIMEOUT_SECONDS = 15
RUN_MEMORY_MB = 256
MAX_OUTPUT_BYTES = 64 * 1024
MAX_STDIN_BYTES = 64 * 1024
MAX_CONCURRENT_RUNS = int(os.getenv("MAX_CONCURRENT_RUNS", "4"))
RUN_QUEUE_WAIT_SECONDS = 20

_runs_in_progress = 0          # green threads are cooperative, so a plain counter is safe
_students_running = set()

# Windows: run student programs as a restricted account (created by
# tools/setup_runner.ps1) inside a Job Object. Without the account, programs
# still get the Job Object limits but run as the server's own user.
if os.name == "nt":
    import sandbox_win
RUNNER_USER = os.getenv("LAB_RUNNER_USER", "")
RUNNER_PASSWORD = os.getenv("LAB_RUNNER_PASSWORD", "")
RUNNER_HOME = Path(os.getenv("LAB_RUNNER_HOME", r"C:\LabRunner"))
RUNNER_SLOTS = int(os.getenv("LAB_RUNNER_SLOTS", "8"))
USE_RUNNER_ACCOUNT = bool(os.name == "nt" and RUNNER_USER and RUNNER_PASSWORD
                          and (RUNNER_HOME / "python" / "python.exe").exists())
if USE_RUNNER_ACCOUNT:
    MAX_CONCURRENT_RUNS = min(MAX_CONCURRENT_RUNS, RUNNER_SLOTS)
    print(f"🔒 Student code runs as the restricted account '{RUNNER_USER}'.")
elif os.name == "nt":
    print("⚠️  Student code runs as the server's own user (with limits). "
          "Run tools/setup_runner.ps1 as administrator to use a restricted account.")
_free_slots = list(range(RUNNER_SLOTS))
# Set when Windows refuses the restricted account's sign-in. From then on no
# code runs (rather than retrying, which locks the account, or running code
# unprotected) until the setup is fixed and the server restarted.
_runner_account_error = None
_ACCOUNT_LOGON_ERRORS = {1326: "wrong password", 1909: "account locked", 1331: "account disabled",
                         1327: "account restriction", 1385: "sign-in type not allowed",
                         1907: "password must be changed", 1330: "password expired"}
COMPILE_MEMORY_MB = 1024


def _sandbox_env(workdir):
    """Only what compilers and interpreters need; nothing from the server's settings."""
    workdir = str(workdir)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": workdir, "USERPROFILE": workdir,
        "TEMP": workdir, "TMP": workdir, "TMPDIR": workdir,
        "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "JAVA_HOME"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _posix_limits(limit_memory):
    """Runs in the child before exec (Linux/macOS only)."""
    def apply():
        if not HAS_RESOURCE:
            return
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (RUN_TIMEOUT_SECONDS + 1, RUN_TIMEOUT_SECONDS + 1))
            resource.setrlimit(resource.RLIMIT_FSIZE, (4 * MAX_OUTPUT_BYTES, 4 * MAX_OUTPUT_BYTES))
            if limit_memory:
                limit = RUN_MEMORY_MB * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:
            pass
    return apply


def _kill_tree(proc):
    try:
        if HAS_PSUTIL:
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                child.kill()
            parent.kill()
        elif os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, 9)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _tree_memory_bytes(proc):
    if not HAS_PSUTIL:
        return 0
    try:
        parent = psutil.Process(proc.pid)
        return sum(p.memory_info().rss for p in [parent, *parent.children(recursive=True)])
    except Exception:
        return 0


def _read_capped(path):
    data = path.read_bytes()[:MAX_OUTPUT_BYTES + 1] if path.exists() else b""
    text = data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    if len(data) > MAX_OUTPUT_BYTES:
        text += f"\n… output cut off at {MAX_OUTPUT_BYTES // 1024} KB"
    return text


def _run_limited(cmd, workdir, timeout, stdin_text="", limit_memory=True,
                 memory_mb=None, max_processes=1):
    """Run cmd in workdir; returns (stdout, stderr, return_code, problem or None)."""
    workdir = Path(workdir)
    out_path, err_path, in_path = workdir / ".stdout", workdir / ".stderr", workdir / ".stdin"
    in_path.write_text(stdin_text or "", encoding="utf-8")
    if os.name == "nt":
        return _run_in_job(cmd, workdir, timeout, in_path, out_path, err_path,
                           memory_mb or RUN_MEMORY_MB, max_processes)

    kwargs = {"cwd": str(workdir), "env": _sandbox_env(workdir)}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
        kwargs["preexec_fn"] = _posix_limits(limit_memory)

    problem = None
    with open(in_path, "rb") as fin, open(out_path, "wb") as fout, open(err_path, "wb") as ferr:
        proc = subprocess.Popen(cmd, stdin=fin, stdout=fout, stderr=ferr, **kwargs)
        started = time.time()
        memory_limit = RUN_MEMORY_MB * 1024 * 1024
        while proc.poll() is None:
            if time.time() - started > timeout:
                problem = f"⏱️ Stopped: took longer than {timeout} seconds (infinite loop, or waiting for input that was not given?)"
            elif limit_memory and _tree_memory_bytes(proc) > memory_limit:
                problem = f"💾 Stopped: used more than {RUN_MEMORY_MB} MB of memory"
            elif out_path.stat().st_size + err_path.stat().st_size > 4 * MAX_OUTPUT_BYTES:
                problem = "📜 Stopped: printed too much output"
            if problem:
                _kill_tree(proc)
                break
            socketio.sleep(0.05)   # lets other students' requests run meanwhile
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    return _read_capped(out_path), _read_capped(err_path), proc.returncode if proc.returncode is not None else -1, problem


def _run_in_job(cmd, workdir, timeout, in_path, out_path, err_path, memory_mb, max_processes):
    """Windows: run inside a Job Object (memory, process count, CPU time; all killed at the end),
    as the restricted account when it is set up."""
    limits = dict(memory_bytes=memory_mb * 1024 * 1024, max_processes=max_processes,
                  cpu_seconds=timeout + 1)
    problem = None
    with open(in_path, "rb") as fin, open(out_path, "wb") as fout, open(err_path, "wb") as ferr:
        if USE_RUNNER_ACCOUNT:
            proc = sandbox_win.JobProcess(cmd, str(workdir), _sandbox_env(workdir), fin, fout, ferr,
                                          user=RUNNER_USER, password=RUNNER_PASSWORD, **limits)
        else:
            proc = sandbox_win.LocalJobProcess(cmd, str(workdir), _sandbox_env(workdir), fin, fout, ferr, **limits)
        try:
            started = time.time()
            while (code := proc.poll()) is None:
                if time.time() - started > timeout:
                    problem = f"⏱️ Stopped: took longer than {timeout} seconds (infinite loop, or waiting for input that was not given?)"
                elif out_path.stat().st_size + err_path.stat().st_size > 4 * MAX_OUTPUT_BYTES:
                    problem = "📜 Stopped: printed too much output"
                if problem:
                    proc.kill()
                    break
                socketio.sleep(0.05)
            for _ in range(100):                     # give the kill a moment to finish
                if (code := proc.poll()) is not None:
                    break
                socketio.sleep(0.02)
            if not problem and proc.hit_memory_limit():
                problem = f"💾 Stopped: used more than {memory_mb} MB of memory"
        finally:
            proc.close()
    return _read_capped(out_path), _read_capped(err_path), code if code is not None else -1, problem


def _tool(name):
    """Full path of a compiler or runtime, so the restricted account need not search PATH."""
    return shutil.which(name) or name


def _build_and_run(language, code, stdin_text, workdir):
    """Compile if needed, then run. Returns (stdout, stderr, return_code)."""
    workdir = Path(workdir)
    if language == "python":
        (workdir / "main.py").write_text(code, encoding="utf-8")
        # -I: ignore PYTHON* settings and the user site folder; -X utf8: UTF-8 output everywhere
        # Not the venv's python.exe: on Windows that is a launcher that starts a second
        # process (blocked by the one-process limit) and it would expose the server's packages.
        python = (str(RUNNER_HOME / "python" / "python.exe") if USE_RUNNER_ACCOUNT
                  else getattr(sys, "_base_executable", sys.executable))
        cmd = [python, "-I", "-X", "utf8", "-u", "main.py"]
        limit_memory, memory_mb = True, RUN_MEMORY_MB
    elif language in ("c", "cpp"):
        ext, compiler = ("c", "gcc") if language == "c" else ("cpp", "g++")
        (workdir / f"main.{ext}").write_text(code, encoding="utf-8")
        binary = "main.exe" if os.name == "nt" else "main"
        out, err, rc, problem = _run_limited([_tool(compiler), f"main.{ext}", "-O1", "-o", binary], workdir,
                                             COMPILE_TIMEOUT_SECONDS, limit_memory=False,
                                             memory_mb=COMPILE_MEMORY_MB, max_processes=16)
        if problem or rc != 0:
            return "", f"🔴 Compilation Error:\n{problem or err or out}", rc
        cmd = [str(workdir / binary)]
        limit_memory, memory_mb = True, RUN_MEMORY_MB
    elif language == "java":
        (workdir / "Main.java").write_text(code, encoding="utf-8")
        out, err, rc, problem = _run_limited([_tool("javac"), "-J-Xmx512m", "-encoding", "UTF-8", "Main.java"],
                                             workdir, COMPILE_TIMEOUT_SECONDS, limit_memory=False,
                                             memory_mb=COMPILE_MEMORY_MB, max_processes=16)
        if problem or rc != 0:
            return "", f"🔴 Compilation Error:\n{problem or err or out}", rc
        # The JVM reserves far more address space than it uses, so cap its heap
        # instead of the OS limit; the memory watcher still applies.
        cmd = [_tool("java"), f"-Xmx{RUN_MEMORY_MB // 2}m", "-Xss8m", "-XX:+UseSerialGC",
               "-Dfile.encoding=UTF-8", "Main"]
        limit_memory, memory_mb = False, RUN_MEMORY_MB * 2   # the JVM itself needs room beyond the heap
    else:
        return "", f"❌ Unsupported language: {language}", -1

    stdout, stderr, rc, problem = _run_limited(cmd, workdir, RUN_TIMEOUT_SECONDS, stdin_text, limit_memory,
                                               memory_mb=memory_mb)
    if problem:
        stderr = (stderr + "\n" if stderr else "") + problem
    return stdout, stderr, rc


def execute_code(language, code, stdin_text=""):
    """Run student code with limits. Returns (stdout, stderr, return_code)."""
    if language == "python" and ("tkinter" in code or "turtle" in code):
        return "", "⚠️ tkinter and turtle are not supported in this environment. GUI applications cannot run on a server.", -1

    global _runs_in_progress, _runner_account_error
    waited = 0.0
    while _runs_in_progress >= MAX_CONCURRENT_RUNS:
        if waited >= RUN_QUEUE_WAIT_SECONDS:
            return "", "⏳ The server is busy running other students' programs. Please try again in a moment.", -1
        socketio.sleep(0.2)
        waited += 0.2

    if _runner_account_error:
        return "", ("🚫 Running code is switched off: the server's restricted account could not sign in "
                    f"({_runner_account_error}). Ask your teacher to re-run tools/setup_runner.ps1 "
                    "and restart the server."), -1

    _runs_in_progress += 1
    slot = None
    if USE_RUNNER_ACCOUNT:
        # Fixed folders the account may write to; the firewall blocks programs started from them
        slot = _free_slots.pop()
        workdir = str(RUNNER_HOME / "work" / f"slot{slot}")
        _empty_folder(workdir)
    else:
        workdir = tempfile.mkdtemp(prefix="lab_exec_")
    try:
        return _build_and_run(language, code, stdin_text, workdir)
    except FileNotFoundError as e:
        missing = e.filename if e.filename else "compiler/interpreter"
        return "", f"❌ Compiler/Interpreter not found: {missing}. Please ensure gcc/g++/javac/python is installed.", -1
    except OSError as e:
        reason = _ACCOUNT_LOGON_ERRORS.get(getattr(e, "winerror", None))
        if USE_RUNNER_ACCOUNT and reason:
            _runner_account_error = reason
            print(f"❌ Restricted account '{RUNNER_USER}' cannot sign in ({reason}); code running is switched off.")
            return execute_code(language, code, stdin_text)   # returns the "switched off" message
        print(f"❌ Execution exception: {type(e).__name__}: {e}")
        return "", f"❌ Execution error: {str(e)}", -1
    except Exception as e:
        print(f"❌ Execution exception: {type(e).__name__}: {e}")
        return "", f"❌ Execution error: {str(e)}", -1
    finally:
        _runs_in_progress -= 1
        if slot is None:
            shutil.rmtree(workdir, ignore_errors=True)
        else:
            _empty_folder(workdir)
            _free_slots.append(slot)


def _empty_folder(folder):
    for entry in Path(folder).iterdir():
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass


def login_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                return redirect(url_for("index"))
            return view(*args, **kwargs)
        return wrapped
    return decorator

# ============ Routes ============
@app.route("/")
def index():
    return render_template("login.html", error=session.pop("login_error", None))

@app.post("/login/student")
def login_student():
    student_id = sanitize_student_id(request.form.get("student_id", ""))
    password = request.form.get("password", "").strip()
    classroom_code = request.form.get("classroom_code", "").strip().upper()

    if not student_id or not password:
        session["login_error"] = "Student ID and password are required."
        return redirect(url_for("index"))

    if not classroom_code:
        session["login_error"] = "Classroom code is required."
        return redirect(url_for("index"))

    try:
        with get_db() as conn:
            cursor = conn.cursor()

            # Check if student exists and is pre-registered.
            # Case-insensitive, so "A1-01" and "a1-01" are the same student;
            # an exact-case match wins if two IDs differ only by case.
            cursor.execute('''SELECT * FROM students
                              WHERE LOWER(student_id) = LOWER(%s) AND is_pre_registered = TRUE
                              ORDER BY (student_id = %s) DESC LIMIT 1''', (student_id, student_id))
            row = cursor.fetchone()

            if row is None:
                session["login_error"] = "Student ID not found. Contact your teacher."
                return redirect(url_for("index"))

            columns = [desc[0] for desc in cursor.description]
            student_account = dict(zip(columns, row))
            # From here on use the ID exactly as stored, not as typed
            student_id = student_account['student_id']

            # Verify password
            if not verify_password(password, student_account['password_hash']):
                session["login_error"] = "Invalid credentials."
                return redirect(url_for("index"))

            # Check if student has a classroom assigned
            if not student_account.get('classroom_id'):
                session["login_error"] = "No classroom assigned. Contact your teacher."
                return redirect(url_for("index"))

            # Verify classroom code matches student's assigned classroom
            cursor.execute('SELECT id FROM classrooms WHERE code = %s', (classroom_code,))
            classroom = cursor.fetchone()
            if not classroom or classroom[0] != student_account['classroom_id']:
                session["login_error"] = "Invalid classroom code."
                return redirect(url_for("index"))

            # Check for duplicate active sessions
            cursor.execute('''SELECT s.is_logged_in, sess.last_active 
                            FROM students s
                            LEFT JOIN sessions sess ON s.student_id = sess.student_id
                            WHERE s.student_id = %s''', (student_id,))
            row = cursor.fetchone()
            if row and row[0]:  # is_logged_in is TRUE
                last_active = row[1]
                allow_login = False
                if last_active is None:
                    allow_login = True
                else:
                    if last_active.tzinfo is None:
                        last_active = last_active.replace(tzinfo=timezone.utc)
                    now = datetime.now(timezone.utc)
                    if last_active > now:
                        last_active = last_active - timedelta(hours=5, minutes=30)
                    time_diff = datetime.now(timezone.utc) - last_active
                    if time_diff.total_seconds() > 30:
                        allow_login = True
                
                if not allow_login:
                    session["login_error"] = "This student ID is already logged in from another device!"
                    return redirect(url_for("index"))
                else:
                    # Reset login flag - session expired
                    cursor.execute('UPDATE students SET is_logged_in = FALSE WHERE student_id = %s', (student_id,))
                    conn.commit()

            # Mark student as logged in
            cursor.execute('UPDATE students SET is_logged_in = TRUE WHERE student_id = %s', (student_id,))
            cursor.execute('UPDATE sessions SET last_active = %s WHERE student_id = %s', 
                        (datetime.now(), student_id,))
            conn.commit()


    except Exception as e:
        session["login_error"] = f"Database error: {str(e)}"
        return redirect(url_for("index"))

    get_or_create_session(student_id)
    # Clear only relevant keys, keep admin session alive
    admin_status = session.get('admin_logged_in', False)
    for key in ['role', 'student_id', 'student_name', 'teacher_id', 
            'teacher_name', 'classroom_id', 'classroom_name', 
            'classroom_code', 'is_admin']:
        session.pop(key, None)
    session['admin_logged_in'] = admin_status
    session["role"] = "student"
    session["student_id"] = student_id
    session["student_name"] = student_account.get('name', f"Student {student_id}")
    session.permanent = True
    return redirect(url_for("student_portal"))
    
@app.post("/login/teacher")
def login_teacher():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()
    classroom_code = request.form.get("classroom_code", "").strip().upper()

    if not username or not password or not classroom_code:
        session["login_error"] = "Username, password and classroom code are required."
        return redirect(url_for("index"))

    teacher = get_teacher_account(username)

    if not teacher or not verify_password(password, teacher.get("password_hash", "")):
        session["login_error"] = "Invalid teacher credentials."
        return redirect(url_for("index"))

    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT id, name FROM classrooms WHERE code = %s', (classroom_code,))
            classroom = cursor.fetchone()
            if not classroom:
                session["login_error"] = "Classroom code not found."
                return redirect(url_for("index"))

            classroom_id = classroom[0]
            classroom_name = classroom[1]

            # Check max 2 teachers per classroom
            teachers_in_classroom = active_teachers.get(classroom_id, set())
            teacher_id = teacher['id']
            
            # Remove current teacher from count (in case they're rejoining)
            teachers_without_current = teachers_in_classroom - {teacher_id}
            
            if len(teachers_without_current) >= 2:
                session["login_error"] = "Classroom is full! Maximum 2 teachers allowed per classroom."
                return redirect(url_for("index"))
            
            # Add teacher to active list
            if classroom_id not in active_teachers:
                active_teachers[classroom_id] = set()
            active_teachers[classroom_id].add(teacher_id)

    except Exception as e:
        session["login_error"] = f"Database error: {str(e)}"
        return redirect(url_for("index"))

    # Clear only relevant keys, keep admin session alive
    admin_status = session.get('admin_logged_in', False)
    for key in ['role', 'student_id', 'student_name', 'teacher_id', 
            'teacher_name', 'classroom_id', 'classroom_name', 
            'classroom_code', 'is_admin']:
        session.pop(key, None)
    session['admin_logged_in'] = admin_status
    session["role"] = "teacher"
    session["teacher_id"] = teacher['id']
    session["teacher_name"] = teacher.get("display_name", "Teacher")
    session["is_admin"] = teacher.get("is_admin", False)
    session["classroom_id"] = classroom_id
    session["classroom_name"] = classroom_name
    session["classroom_code"] = classroom_code
    session.permanent = True
    return redirect(url_for("teacher_dashboard"))

@app.route("/logout")
def logout():
    student_id = session.get("student_id")
    teacher_id = session.get("teacher_id")
    classroom_id = session.get("classroom_id")
    
    # Remove teacher from active classroom
    if teacher_id and classroom_id:
        if classroom_id in active_teachers:
            active_teachers[classroom_id].discard(teacher_id)
    
    if student_id:
        try:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute('UPDATE students SET is_logged_in = FALSE WHERE student_id = %s', (student_id,))
                conn.commit()
        except:
            pass
    session.clear()
    if student_id and request.args.get("reason") == "fullscreen":
        session["login_error"] = ("You were logged out for leaving fullscreen. "
                                  "Your teacher can see this. Log in again to continue.")
    return redirect(url_for("index"))

@app.route("/student/portal")
@login_required("student")
def student_portal():
    student_id = session["student_id"]
    session_data = get_or_create_session(student_id)
    student_account = get_student_account(student_id)
    directory = student_dir(student_id)
    directory.mkdir(parents=True, exist_ok=True)
    current_file = session_data.get("current_file") or main_filename(session_data.get("language", "python"))
    
    workspace_options = []
    for language, meta in SUPPORTED_LANGUAGES.items():
        filename = main_filename(language)
        path = directory / filename
        workspace_options.append({
            "language": language, "label": meta["label"], "filename": filename,
            "exists": path.exists(), "active": filename == current_file,
        })
    
    return render_template("student_portal.html",
        student=serialize_student(student_id, session_data, student_account),
        workspace_options=workspace_options)

@app.post("/student/select-workspace")
@login_required("student")
def select_workspace():
    language = request.form.get("language", "python")
    if language not in SUPPORTED_LANGUAGES:
        return redirect(url_for("student_portal"))
    
    student_id = session["student_id"]
    session_data = get_or_create_session(student_id)
    current_code = session_data.get("code") or default_code(language)
    current_file = save_current_code(student_id, language, current_code)
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE sessions SET language = %s, current_file = %s, code = %s WHERE student_id = %s', 
                          (language, current_file, current_code, student_id))
            conn.commit()
    except:
        pass
    
    return redirect(url_for("student_workspace"))

@app.route("/student/workspace")
@login_required("student")
def student_workspace():
    student_id = session["student_id"]
    session_data = get_or_create_session(student_id)
    student_account = get_student_account(student_id)
    
    if not session_data.get("current_file"):
        current_file = save_current_code(student_id, session_data["language"], session_data["code"])
        try:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute('UPDATE sessions SET current_file = %s WHERE student_id = %s', (current_file, student_id))
                conn.commit()
        except:
            pass
    
    return render_template("student.html", student_id=student_id,
        student=serialize_student(student_id, session_data, student_account))

@app.route("/teacher")
@login_required("teacher")
def teacher_dashboard():
    return render_template("teacher.html", 
                         teacher_name=session.get("teacher_name", "Teacher"),
                         classroom_name=session.get("classroom_name", "Classroom"),
                         classroom_code=session.get("classroom_code", ""))

# ============ MONITORING ROUTES ============
@app.route("/monitoring")
@login_required("teacher")
def monitoring_dashboard():
    return render_template("monitoring.html")

@app.route("/api/monitoring/stats")
@login_required("teacher")
def get_monitoring_stats():
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            
            cursor.execute('SELECT COUNT(*) FROM teachers')
            teachers_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM classrooms')
            classrooms_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM students')
            students_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM versions')
            versions_count = cursor.fetchone()[0]
            
            cursor.execute('SELECT version()')
            db_version = cursor.fetchone()[0]
            
            cursor.execute('SELECT pg_database_size(current_database())')
            db_size_bytes = cursor.fetchone()[0]
            db_size = f"{round(db_size_bytes / 1024 / 1024, 2)} MB"

            now = datetime.now(timezone.utc)
            cursor.execute('''SELECT COUNT(*) FROM sessions 
                              WHERE last_active > %s AND status = 'active' ''', 
                           (now.replace(second=0, microsecond=0) - timedelta(minutes=5),))
            active_students = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM sessions WHERE verified = TRUE')
            verified_students = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM sessions WHERE warning_count > 0')
            warning_students = cursor.fetchone()[0]

            cursor.execute('''SELECT c.name, COUNT(s.id) as count 
                              FROM classrooms c 
                              LEFT JOIN students s ON c.id = s.classroom_id 
                              GROUP BY c.name''')
            distribution = [{"name": row[0], "students": row[1]} for row in cursor.fetchall()]

        cpu_percent = 0
        mem_percent = 0
        mem_avail_gb = 0
        
        if HAS_PSUTIL:
            cpu_percent = psutil.cpu_percent(interval=0.1)
            mem = psutil.virtual_memory()
            mem_percent = mem.percent
            mem_avail_gb = round(mem.available / (1024**3), 2)
        else:
            try:
                with open('/proc/loadavg', 'r') as f:
                    load = float(f.read().split()[0])
                    cpu_percent = min(100, load * 10)
            except:
                cpu_percent = 0
            try:
                with open('/proc/meminfo', 'r') as f:
                    lines = f.readlines()
                    total = int([l for l in lines if l.startswith('MemTotal:')][0].split()[1])
                    avail = int([l for l in lines if l.startswith('MemAvailable:')][0].split()[1])
                    mem_percent = ((total - avail) / total) * 100
                    mem_avail_gb = round(avail / 1024 / 1024, 2)
            except:
                mem_percent = 0
                mem_avail_gb = 0

        return jsonify({
            "database": {
                "postgresql_version": db_version.split(',')[0],
                "size": db_size,
                "teachers": teachers_count,
                "classrooms": classrooms_count,
                "students": students_count,
                "versions": versions_count
            },
            "students": {
                "active": active_students,
                "verified": verified_students,
                "with_warnings": warning_students
            },
            "system": {
                "cpu_percent": cpu_percent,
                "memory_percent": mem_percent,
                "memory_available_gb": mem_avail_gb,
                "timestamp": datetime.now(timezone.utc).isoformat()
            },
            "classrooms": {
                "distribution": distribution
            }
        })
    except Exception as e:
        print(f"Monitoring Stats Error: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/api/monitoring/activity")
@login_required("teacher")
def get_monitoring_activity():
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
            cursor.execute('''
                SELECT s.student_id, s.name, c.name as classroom, 
                       sess.status, sess.last_active, sess.warning_count
                FROM students s
                JOIN sessions sess ON s.student_id = sess.student_id
                LEFT JOIN classrooms c ON s.classroom_id = c.id
                WHERE sess.last_active > %s
                ORDER BY sess.last_active DESC
                LIMIT 50
            ''', (cutoff,))
            
            activity = []
            for row in cursor.fetchall():
                activity.append({
                    "student_id": row[0],
                    "name": row[1],
                    "classroom": row[2] or "Unassigned",
                    "status": row[3],
                    "last_active": serialize_datetime(row[4]),
                    "warning_count": row[5] or 0
                })
            return jsonify({"activity": activity})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ CLASSROOM MANAGEMENT ============
def teacher_classroom(requested=None):
    """The classroom a teacher request may act on: the one they logged in to.
    Only an admin teacher may name another one."""
    if session.get("is_admin") and requested:
        return requested
    return session.get("classroom_id")


def student_in_classroom(student_id, classroom_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT 1 FROM students WHERE LOWER(student_id) = LOWER(%s) AND classroom_id = %s',
                           (student_id, classroom_id))
            return cursor.fetchone() is not None
    except Exception:
        return False


@app.route("/api/classrooms", methods=["GET"])
@login_required("teacher")
def manage_classrooms():
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT id, name, code, created_at FROM classrooms')
            classrooms = []
            for row in cursor.fetchall():
                columns = [desc[0] for desc in cursor.description]
                data = dict(zip(columns, row))
                data['created_at'] = serialize_datetime(data.get('created_at'))
                classrooms.append(data)
            return jsonify({"classrooms": classrooms})
    except Exception as e:
        print(f"Error fetching classrooms: {e}")
        return jsonify({"classrooms": []})

@app.route("/api/classroom/<classroom_id>/students")
@login_required("teacher")
def classroom_students(classroom_id):
    # Get classroom_id from teacher's session instead
    session_classroom_id = session.get("classroom_id")
    
    # Make sure teacher can only see their own logged in classroom
    if str(session_classroom_id) != str(classroom_id):
        return jsonify({"error": "Unauthorized"}), 403
    
    return jsonify({"students": get_classroom_students(classroom_id)})

# Deleting classrooms and students is admin-only: see /admin/delete_classroom
# and /admin/delete_student (server machine only).

@app.route("/api/teachers", methods=["GET", "POST"])
@login_required("teacher")
def manage_teachers():
    is_admin = session.get("is_admin", False)
    
    if not is_admin:
        return jsonify({"error": "Admin access required"}), 403
    
    if request.method == "POST":
        try:
            raw_data = request.get_data(as_text=True)
            data = json.loads(raw_data) if raw_data else {}
        except json.JSONDecodeError:
            return jsonify({"error": "Invalid JSON"}), 400
        
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()
        display_name = data.get("display_name", "").strip()
        is_new_admin = data.get("is_admin", False)
        
        if not username or not password or not display_name:
            return jsonify({"error": "All fields required"}), 400
        
        try:
            with get_db() as conn:
                cursor = conn.cursor()
                password_hash = hash_password(password)
                cursor.execute('INSERT INTO teachers (username, password_hash, display_name, is_admin) VALUES (%s, %s, %s, %s)',
                              (username, password_hash, display_name, is_new_admin))
                conn.commit()
                return jsonify({"success": True, "teacher_id": cursor.lastrowid})
        except Exception as e:
            return jsonify({"error": f"Username already exists: {str(e)}"}), 400
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT id, username, display_name, is_admin, created_at FROM teachers')
            teachers = []
            for row in cursor.fetchall():
                columns = [desc[0] for desc in cursor.description]
                data = dict(zip(columns, row))
                data['created_at'] = serialize_datetime(data.get('created_at'))
                # Don't send password hashes
                data.pop('password_hash', None)
                teachers.append(data)
            return jsonify({"teachers": teachers})
    except:
        return jsonify({"teachers": []})

@app.route("/api/teachers/<teacher_id>", methods=["DELETE"])
@login_required("teacher")
def delete_teacher(teacher_id):
    is_admin = session.get("is_admin", False)
    
    if not is_admin:
        return jsonify({"error": "Admin access required"}), 403
    
    # Prevent deleting yourself
    if str(session.get("teacher_id")) == str(teacher_id):
        return jsonify({"error": "Cannot delete your own account"}), 400
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('DELETE FROM teachers WHERE id = %s', (teacher_id,))
            conn.commit()
        return jsonify({"success": True, "message": "Teacher deleted"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ STUDENT CODE VIEW ============
@app.route("/api/student/<student_id>/code")
@login_required("teacher")
def student_code(student_id):
    safe_id = sanitize_student_id(student_id)
    if not student_in_classroom(safe_id, teacher_classroom()):
        return jsonify({"files": [], "error": "Student not found in your classroom"}), 404
    directory = student_dir(safe_id)
    if not directory.exists():
        return jsonify({"files": [], "error": "No files found"})
    files = []
    for file_path in directory.iterdir():
        if file_path.is_file() and file_path.name != "desktop.ini":
            files.append({"name": file_path.name, "content": file_path.read_text(encoding="utf-8"),
                         "size": file_path.stat().st_size})
    session_data = get_or_create_session(safe_id)
    return jsonify({"student_id": safe_id, "files": sorted(files, key=lambda f: f["name"]),
                   "current_code": session_data.get("code", ""), "language": session_data.get("language", "python")})

@app.route("/api/student/<student_id>/classroom")
@login_required("student")
def student_classroom(student_id):
    safe_id = sanitize_student_id(student_id)
    if safe_id != session.get("student_id"):
        return jsonify({"error": "Unauthorized"}), 403
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''SELECT c.id, c.name, c.code FROM students s
                LEFT JOIN classrooms c ON s.classroom_id = c.id WHERE s.student_id = %s''', (safe_id,))
            row = cursor.fetchone()
            if row and row[1]:
                columns = [desc[0] for desc in cursor.description]
                return jsonify({"classroom": dict(zip(columns, row))})
            return jsonify({"classroom": None})
    except:
        return jsonify({"classroom": None})

# ============ EXAM MODE CONTROLS ============
@app.route("/api/exam-mode", methods=["POST"])
@login_required("teacher")
def toggle_exam_mode():
    is_admin = session.get("is_admin", False)
    
    try:
        raw_data = request.get_data(as_text=True)
        data = json.loads(raw_data) if raw_data else {}
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON"}), 400
    
    # Only the teacher's own classroom (it used to switch every classroom at once)
    classroom_id = teacher_classroom(data.get("classroom_id"))
    if not classroom_id:
        return jsonify({"error": "No classroom selected"}), 400
    enable = bool(data.get("enable", True))
    lock_registration = bool(data.get("lock_registration", False))
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE classrooms SET exam_mode = %s, registration_locked = %s WHERE id = %s',
                           (enable, lock_registration, classroom_id))
            conn.commit()

        broadcast_teacher_state(classroom_id=classroom_id)
        return jsonify({"success": True, "exam_mode": enable, "registration_locked": lock_registration})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ BULK STUDENT IMPORT (CSV) ============
@app.route("/api/students/import", methods=["POST"])
@login_required("teacher")
def import_students():
    teacher_id = session.get("teacher_id")
    is_admin = session.get("is_admin", False)
    
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    
    file = request.files['file']
    classroom_id = teacher_classroom(request.form.get('classroom_id'))
    if not classroom_id:
        return jsonify({"error": "No classroom selected"}), 400
    
    if not file.filename.endswith('.csv'):
        return jsonify({"error": "Please upload a CSV file"}), 400
    
    try:
        import csv
        from io import StringIO
        
        content = file.read().decode('utf-8')
        reader = csv.DictReader(StringIO(content))
        
        imported_count = 0
        errors = []
        
        with get_db() as conn:
            cursor = conn.cursor()
            
            for row in reader:
                student_id = row.get('student_id', '').strip()
                name = row.get('name', '').strip()
                password = row.get('password', student_id).strip()  # Default password = student_id
                
                if not student_id or not name:
                    errors.append(f"Missing fields for row: {row}")
                    continue
                
                try:
                    password_hash = hash_password(password)
                    # An existing student is only updated if already in this classroom
                    # (or in none): an import must not take students from another class.
                    cursor.execute('''INSERT INTO students (student_id, password_hash, name, classroom_id, is_pre_registered)
                                     VALUES (%s, %s, %s, %s, TRUE)
                                     ON CONFLICT (student_id) DO UPDATE SET name = EXCLUDED.name,
                                         classroom_id = EXCLUDED.classroom_id, is_pre_registered = TRUE
                                     WHERE students.classroom_id IS NULL OR students.classroom_id = EXCLUDED.classroom_id
                                     RETURNING id''',
                                  (student_id, password_hash, name, classroom_id))
                    if cursor.fetchone() is None:
                        errors.append(f"{student_id} belongs to another classroom (ask the admin to move them)")
                        continue
                    imported_count += 1
                except Exception as e:
                    errors.append(f"Error importing {student_id}: {str(e)}")
            
            conn.commit()
        
        return jsonify({
            "success": True,
            "imported": imported_count,
            "errors": errors[:10]  # Limit error messages
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ EXPORT SUBMISSIONS (ZIP) ============
@app.route("/api/export/submissions", methods=["POST"])
@login_required("teacher")
def export_submissions():
    import zipfile
    from io import BytesIO
    
    try:
        raw_data = request.get_data(as_text=True)
        data = json.loads(raw_data) if raw_data else {}
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON"}), 400
    
    classroom_id = teacher_classroom(data.get('classroom_id'))
    if not classroom_id:
        return jsonify({"error": "No classroom selected"}), 400

    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT student_id, name FROM students WHERE classroom_id = %s', (classroom_id,))
            students = cursor.fetchall()
        
        # Create ZIP in memory
        zip_buffer = BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for student_id, name in students:
                student_path = student_dir(student_id)
                if student_path.exists():
                    for file_path in student_path.iterdir():
                        if file_path.is_file():
                            # Create folder structure: StudentName_StudentID/filename
                            arcname = f"{name}_{student_id}/{file_path.name}"
                            zip_file.write(file_path, arcname)
        
        zip_buffer.seek(0)
        
        response = make_response(zip_buffer.getvalue())
        response.headers['Content-Type'] = 'application/zip'
        response.headers['Content-Disposition'] = 'attachment; filename=submissions.zip'
        return response
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ CLEAR ALL ============
def reset_student_sessions(classroom_id, student_id=None):
    """Reset warning counters and verification for one classroom (or one
    student in it). Accounts, code and saved versions are kept.
    Returns the number of sessions reset."""
    counters = ", ".join(f"{col} = 0" for col in COUNTER_COLUMNS)
    sql = f'''UPDATE sessions SET warning_count = 0, {counters},
                  verified = FALSE, verified_at = NULL, verified_by = NULL, status = 'idle'
              WHERE student_id IN (SELECT student_id FROM students WHERE classroom_id = %s)'''
    params = [classroom_id]
    if student_id:
        sql += ' AND student_id = %s'
        params.append(student_id)
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        count = cursor.rowcount
        conn.commit()
    return count

@app.route("/api/clear-all", methods=["POST"])
@login_required("teacher")
def clear_all_students():
    # Previously this deleted EVERY student in EVERY classroom. Now it only
    # resets warnings and verification in the teacher's own classroom.
    classroom_id = session.get("classroom_id")
    if not classroom_id:
        return jsonify({"error": "No classroom selected"}), 400
    try:
        count = reset_student_sessions(classroom_id)
        broadcast_teacher_state(classroom_id=classroom_id)
        return jsonify({"success": True,
                        "message": f"Reset warnings and verification for {count} students"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/student/<student_id>/reset", methods=["POST"])
@login_required("teacher")
def reset_student(student_id):
    classroom_id = session.get("classroom_id")
    student_id = sanitize_student_id(student_id)
    if not classroom_id or not student_id:
        return jsonify({"error": "No classroom or student selected"}), 400
    try:
        if not reset_student_sessions(classroom_id, student_id):
            return jsonify({"error": "Student not found in your classroom"}), 404
        broadcast_teacher_state(classroom_id=classroom_id)
        return jsonify({"success": True, "message": f"Reset warnings and verification for {student_id}"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ============ CODE EXECUTION ============
@app.route("/run", methods=["POST"])
@login_required("student")
def run_code():
    
    try:
        raw_data = request.get_data(as_text=True)
        payload = json.loads(raw_data) if raw_data else {}
    except json.JSONDecodeError:
        return jsonify({"output": "", "error": "Invalid JSON payload"}), 400
    
    student_id = sanitize_student_id(payload.get("student_id", ""))
    language = payload.get("language", "python")
    code = payload.get("code", "")
    stdin_text = payload.get("stdin") or ""

    if student_id.lower() != session.get("student_id", "").lower():
        return jsonify({"output": "", "error": "Unauthorized"}), 403
    student_id = session["student_id"]
    if language not in SUPPORTED_LANGUAGES:
        return jsonify({"output": "", "error": f"Unsupported language: {language}"}), 400
    if not isinstance(stdin_text, str) or len(stdin_text.encode("utf-8")) > MAX_STDIN_BYTES:
        return jsonify({"output": "", "error": f"Program input is too long (max {MAX_STDIN_BYTES // 1024} KB)."}), 400
    if student_id in _students_running:
        return jsonify({"output": "", "error": "Your previous run is still going. Wait for it to finish."}), 429

    get_or_create_session(student_id)

    _students_running.add(student_id)
    try:
        output, error, return_code = execute_code(language, code, stdin_text)
    except Exception as exc:
        return jsonify({"output": "", "error": f"Unexpected error: {str(exc)}"}), 500
    finally:
        _students_running.discard(student_id)

    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''UPDATE sessions SET status = %s, last_active = %s,
                                  last_run_at = %s, last_run_exit = %s, last_run_stdin = %s,
                                  last_run_stdout = %s, last_run_stderr = %s
                              WHERE student_id = %s''',
                           ('active', datetime.now(timezone.utc), datetime.now(timezone.utc), return_code,
                            _clip(stdin_text), _clip(output), _clip(error), student_id))
            conn.commit()
    except Exception as e:
        print(f"Saving run result failed: {e}")
    
    broadcast_teacher_state(classroom_id=get_student_classroom_id(student_id))
    
    result = {"output": output, "error": error, "return_code": return_code}
    response = make_response(jsonify(result))
    response.headers['Content-Type'] = 'application/json'
    return response
# ============ SocketIO Events ============
@socketio.on("connect")
def handle_connect():
    print(f"Client connected: {request.sid}")

@socketio.on("disconnect")
def handle_disconnect(*args):
    print(f"Client disconnected: {request.sid}")
    disconnected_student_id = None
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT student_id FROM sessions WHERE active_socket_id = %s', (request.sid,))
            row = cursor.fetchone()
            if row:
                disconnected_student_id = row[0]
                cursor.execute('''UPDATE sessions SET active_socket_id = NULL, 
                                online_status = %s WHERE active_socket_id = %s''',
                                ('offline', request.sid))
                cursor.execute('UPDATE students SET is_logged_in = FALSE WHERE student_id = %s', 
                              (disconnected_student_id,))
            else:
                cursor.execute('UPDATE sessions SET active_socket_id = NULL WHERE active_socket_id = %s', 
                              (request.sid,))
            conn.commit()
    except Exception as e:
        print(f"Disconnect error: {e}")

        
@socketio.on("register_student")
def register_student(data):
    # Use the logged-in student from the session cookie, never the ID the
    # browser claims: the room carries private messages for that student.
    if session.get("role") != "student" or not session.get("student_id"):
        emit("server_error", {"message": "Please log in again."})
        return
    student_id = session["student_id"]

    join_room(student_id)
    
    # Track active socket and set online status
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''UPDATE sessions SET active_socket_id = %s, 
                            online_status = %s, last_active = %s 
                            WHERE student_id = %s''', 
                            (request.sid, 'online', datetime.now(), student_id))
            conn.commit()
    except:
        pass
    
    session_data = get_or_create_session(student_id)
    student_account = get_student_account(student_id)
    emit("student_state", serialize_student(student_id, session_data, student_account), room=student_id)
    broadcast_teacher_state(classroom_id=get_student_classroom_id(student_id))

    # Announcements sent while this student was away (only to this socket)
    for item in unseen_announcements(student_id):
        emit("announcement", item)

@socketio.on("register_teacher")
def register_teacher():
    # Get classroom from session (set during login)
    classroom_id = session.get("classroom_id")
    teacher_name = session.get("teacher_name", "Teacher")

    if session.get("role") != "teacher" or not classroom_id:
        emit("teacher_state", {"students": {}, "error": "No classroom assigned"})
        return

    # Only this classroom's updates reach this teacher
    join_room(teacher_room(classroom_id))
    emit("announcements", {"items": announcement_summary(classroom_id)})
    
    # Only get students from teacher's classroom
    students = get_all_sessions(classroom_id)
    emit("teacher_state", teacher_payload(students, classroom_id))
    
    # Notify all students in this classroom who their teacher is
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT student_id FROM students WHERE classroom_id = %s', (classroom_id,))
            student_ids = [row[0] for row in cursor.fetchall()]
        
        for student_id in student_ids:
            socketio.emit("teacher_assigned", {
                "teacher_name": teacher_name
            }, room=student_id)
    except:
        pass

def session_student_id():
    """The logged-in student for this connection, never an ID the browser sends."""
    if session.get("role") != "student":
        return None
    return session.get("student_id")


FILE_WRITE_INTERVAL = 10        # seconds; the code file is also written with every snapshot
_last_file_write = {}

@socketio.on("code_update")
def on_code_update(data):
    """Sent on every keystroke, so it must stay cheap: one query, no file write.

    The database always has the latest code. The file on disk, the version
    history and the full student state are updated with snapshots, which the
    page sends after 4 seconds without typing (and on language change).
    """
    student_id = session_student_id()
    if not student_id:
        return
    language = data.get("language")
    if language not in SUPPORTED_LANGUAGES:
        language = None
    code = data.get("code", "")
    if not isinstance(code, str):
        code = ""
    snapshot_requested = bool(data.get("snapshot"))
    now = datetime.now(timezone.utc)
    snapshot_sql = ", last_saved = %(now)s, last_snapshot_at = %(now)s" if snapshot_requested else ""
    sql = (f"""UPDATE sessions s SET language = COALESCE(%(language)s, s.language), code = %(code)s,
                   status = 'active', last_active = %(now)s{snapshot_sql}
               FROM students st WHERE s.student_id = %(sid)s AND st.student_id = s.student_id
               RETURNING st.classroom_id, s.language""")
    params = {"language": language, "code": code, "now": now, "sid": student_id}
    row = None
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            row = cursor.fetchone()
            conn.commit()
        if row is None:                         # no session row yet
            get_or_create_session(student_id)
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute(sql, params)
                row = cursor.fetchone()
                conn.commit()
    except Exception as e:
        print(f"DB update error: {e}")
    if row is None:
        return
    classroom_id, language = row

    if snapshot_requested or time.time() - _last_file_write.get(student_id, 0) >= FILE_WRITE_INTERVAL:
        _last_file_write[student_id] = time.time()
        try:
            save_current_code(student_id, language, code)
        except OSError as e:
            print(f"Could not write the code file for {student_id}: {e}")

    if snapshot_requested:
        save_student_version(student_id, language, code, data.get("reason", "autosave"))
        state = serialize_student(student_id, get_or_create_session(student_id), get_student_account(student_id))
    else:
        # Only what this keystroke changed; the page merges it into what it has.
        state = {"code": code, "language": language, "status": "active",
                 "last_active": serialize_datetime(now)}
    emit("student_state", {**state, "snapshot_created": snapshot_requested}, room=student_id)
    broadcast_teacher_state(classroom_id=classroom_id)

@socketio.on("status_update")
def on_status_update(data):
    student_id = session_student_id()
    if not student_id:
        return
    status = str(data.get("status", "idle"))[:40]
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            column = VIOLATION_COLUMNS.get(status)
            if column:
                # Atomic increment of the total and of this violation's own counter.
                # `column` comes from the fixed VIOLATION_COLUMNS map, never from the client.
                cursor.execute(f'''UPDATE sessions SET
                    status = %s,
                    last_active = %s,
                    warning_count = COALESCE(warning_count, 0) + 1,
                    {column} = COALESCE({column}, 0) + 1
                    WHERE student_id = %s''',
                    (status, datetime.now(timezone.utc), student_id))
            else:
                cursor.execute('''UPDATE sessions SET status = %s, last_active = %s
                    WHERE student_id = %s''',
                    (status, datetime.now(timezone.utc), student_id))
            conn.commit()
    except Exception as e:
        print(f"Status update error: {e}")
        return
    
    session_data = get_or_create_session(student_id)
    student_account = get_student_account(student_id)
    emit("student_state", serialize_student(student_id, session_data, student_account), room=student_id)
    broadcast_teacher_state(classroom_id=get_student_classroom_id(student_id))

@socketio.on("teacher_action")
def on_teacher_action(data):
    student_id = sanitize_student_id(data.get("student_id", ""))
    action = data.get("action")
    # Only a logged-in teacher, only for a student in their classroom, under their own name
    if session.get("role") != "teacher":
        return
    teacher_name = session.get("teacher_name", "Teacher")
    # Locking was removed; "verify" is the only teacher action left.
    if not student_id or action != "verify":
        return
    if not student_in_classroom(student_id, teacher_classroom()):
        return
    session_data = get_or_create_session(student_id)
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE sessions SET verified = TRUE, verified_at = %s, verified_by = %s WHERE student_id = %s',
                          (datetime.now(timezone.utc), teacher_name, student_id))
            save_student_version(student_id, session_data.get("language", "python"),
                               session_data.get("code", ""), "verified")
            conn.commit()
    except Exception as e:
        print(f"Verify error: {e}")
    updated = get_or_create_session(student_id)
    emit("student_state", serialize_student(student_id, updated, get_student_account(student_id)),
         room=student_id)
    # Get classroom_id for this student and broadcast only to that classroom
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT classroom_id FROM students WHERE student_id = %s', (student_id,))
            row = cursor.fetchone()
            if row and row[0]:
                broadcast_teacher_state(classroom_id=row[0])
            else:
                broadcast_teacher_state(classroom_id=get_student_classroom_id(student_id))
    except:
        broadcast_teacher_state(classroom_id=get_student_classroom_id(student_id))

# ============ ANNOUNCEMENTS ============
# A teacher sends a message to the whole classroom or to one student. It pops
# up on the student's screen; students who were offline see it when they next
# connect (within ANNOUNCEMENT_WINDOW_HOURS). "Got it" is recorded so the
# teacher sees "seen by N / M".
ANNOUNCEMENT_MAX_LENGTH = 1000
ANNOUNCEMENT_WINDOW_HOURS = 8

def _announcement_payload(row):
    ann_id, student_id, teacher_name, message, created_at = row
    return {"id": ann_id, "private": student_id is not None, "teacher_name": teacher_name,
            "message": message, "created_at": serialize_datetime(created_at)}

def announcement_summary(classroom_id, limit=20):
    """Recent announcements for a classroom, with how many students saw each."""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('''SELECT a.id, a.student_id, a.message, a.created_at,
                    (SELECT COUNT(*) FROM announcement_reads r WHERE r.announcement_id = a.id),
                    CASE WHEN a.student_id IS NULL
                         THEN (SELECT COUNT(*) FROM students s WHERE s.classroom_id = a.classroom_id)
                         ELSE 1 END
                FROM announcements a WHERE a.classroom_id = %s
                ORDER BY a.created_at DESC, a.id DESC LIMIT %s''', (classroom_id, limit))
            return [{"id": r[0], "student_id": r[1], "message": r[2],
                     "created_at": serialize_datetime(r[3]), "seen": r[4], "total": r[5]}
                    for r in cursor.fetchall()]
    except Exception as e:
        print(f"Announcement summary error: {e}")
        return []

def push_announcement_summary(classroom_id):
    socketio.emit("announcements", {"items": announcement_summary(classroom_id)},
                  room=teacher_room(classroom_id))

def unseen_announcements(student_id):
    """Recent announcements for this student that they have not marked seen."""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(f'''SELECT a.id, a.student_id, a.teacher_name, a.message, a.created_at
                FROM announcements a
                JOIN students s ON s.student_id = %s AND s.classroom_id = a.classroom_id
                WHERE (a.student_id IS NULL OR a.student_id = %s)
                  AND a.created_at > CURRENT_TIMESTAMP - INTERVAL '{int(ANNOUNCEMENT_WINDOW_HOURS)} hours'
                  AND NOT EXISTS (SELECT 1 FROM announcement_reads r
                                  WHERE r.announcement_id = a.id AND r.student_id = %s)
                ORDER BY a.created_at, a.id''', (student_id, student_id, student_id))
            return [_announcement_payload(row) for row in cursor.fetchall()]
    except Exception as e:
        print(f"Unseen announcements error: {e}")
        return []

@socketio.on("send_announcement")
def on_send_announcement(data):
    """Teacher -> whole classroom (no student_id) or one student. Returns an ack."""
    classroom_id = session.get("classroom_id")
    if session.get("role") != "teacher" or not classroom_id:
        return {"ok": False, "error": "Only a logged-in teacher can send announcements."}
    data = data or {}
    message = str(data.get("message", "")).strip()[:ANNOUNCEMENT_MAX_LENGTH]
    if not message:
        return {"ok": False, "error": "Write a message first."}
    target = sanitize_student_id(str(data.get("student_id") or "")) or None
    teacher_name = session.get("teacher_name", "Teacher")
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT student_id FROM students WHERE classroom_id = %s', (classroom_id,))
            classroom_students = [r[0] for r in cursor.fetchall()]
            if target and target not in classroom_students:
                return {"ok": False, "error": f"{target} is not in your classroom."}
            cursor.execute('''INSERT INTO announcements (classroom_id, student_id, teacher_name, message)
                              VALUES (%s, %s, %s, %s) RETURNING id, student_id, teacher_name, message, created_at''',
                           (classroom_id, target, teacher_name, message))
            payload = _announcement_payload(cursor.fetchone())
            conn.commit()
    except Exception as e:
        print(f"Send announcement error: {e}")
        return {"ok": False, "error": "Could not save the announcement."}

    # Each student's browser is in a room named after their student ID
    for student_id in ([target] if target else classroom_students):
        socketio.emit("announcement", payload, room=student_id)
    push_announcement_summary(classroom_id)
    return {"ok": True, "id": payload["id"]}

@socketio.on("announcement_seen")
def on_announcement_seen(data):
    """Student clicked "Got it". The student comes from the session, not the payload."""
    student_id = session.get("student_id")
    if session.get("role") != "student" or not student_id:
        return
    try:
        announcement_id = int((data or {}).get("id"))
    except (TypeError, ValueError):
        return
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            # Only record it if the announcement was really meant for this student
            cursor.execute('''INSERT INTO announcement_reads (announcement_id, student_id)
                SELECT a.id, %s FROM announcements a
                JOIN students s ON s.student_id = %s AND s.classroom_id = a.classroom_id
                WHERE a.id = %s AND (a.student_id IS NULL OR a.student_id = %s)
                ON CONFLICT DO NOTHING
                RETURNING announcement_id''', (student_id, student_id, announcement_id, student_id))
            recorded = cursor.fetchone() is not None
            conn.commit()
    except Exception as e:
        print(f"Announcement seen error: {e}")
        return
    if recorded:
        push_announcement_summary(get_student_classroom_id(student_id))

# ============ Gunicorn Entry Point ============
def create_app():
    # Gunicorn never runs the __main__ block, so set up storage here too.
    ensure_storage()
    return app


# ============ ADMIN PANEL ============
# The admin password comes from .env (ADMIN_PASSWORD); without it the admin page stays closed.
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
_admin_password = os.getenv("ADMIN_PASSWORD", "")
ADMIN_PASSWORD_HASH = (bcrypt.hashpw(_admin_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
                       if _admin_password else None)
del _admin_password

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.remote_addr not in ('127.0.0.1', '::1'):
        abort(404)
    if not ADMIN_PASSWORD_HASH:
        return render_template('admin.html', page='login',
                               error="The admin page is off: add ADMIN_PASSWORD=... to .env and restart the server.")
    if request.method == 'POST':
        username = request.form.get('username') or ''
        password = request.form.get('password') or ''
        if username == ADMIN_USERNAME and bcrypt.checkpw(password.encode('utf-8'), ADMIN_PASSWORD_HASH.encode('utf-8')):
            session['admin_logged_in'] = True
            return redirect('/admin')
        return render_template('admin.html', page='login', error="Invalid credentials")
    return render_template('admin.html', page='login', error=None)

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect('/admin/login')

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        # Block anyone not on the server machine
        if request.remote_addr not in ('127.0.0.1', '::1'):
            abort(404)
        if not session.get('admin_logged_in'):
            return redirect('/admin/login')
        return f(*args, **kwargs)
    return decorated

@app.route('/admin')
@admin_required
def admin_dashboard():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT id, username, display_name FROM teachers')
        teachers = cursor.fetchall()
        cursor.execute('SELECT id, name, code FROM classrooms')
        classrooms = cursor.fetchall()
        cursor.execute('''SELECT s.id, s.student_id, s.name, 
                COALESCE(c.name, 'No Classroom') as classroom_name
                FROM students s
                LEFT JOIN classrooms c ON s.classroom_id = c.id''')
        students = cursor.fetchall()
    return render_template('admin.html', page='dashboard',
                         teachers=teachers, classrooms=classrooms, students=students)

@app.route('/admin/add_teacher', methods=['POST'])
@admin_required
def admin_add_teacher():
    username = request.form.get('username')
    password = request.form.get('password')
    display_name = request.form.get('display_name')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            cursor.execute('INSERT INTO teachers (username, password_hash, display_name) VALUES (%s, %s, %s)',
                         (username, hashed, display_name))
            conn.commit()
    except Exception as e:
        print(f"Error adding teacher: {e}")
    return redirect('/admin?tab=teachers')

@app.route('/admin/delete_teacher/<int:teacher_id>')
@admin_required
def admin_delete_teacher(teacher_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('DELETE FROM teachers WHERE id = %s', (teacher_id,))
            conn.commit()
    except Exception as e:
        print(f"Error deleting teacher: {e}")
    return redirect('/admin?tab=teachers')

@app.route('/admin/add_classroom', methods=['POST'])
@admin_required
def admin_add_classroom():
    name = request.form.get('name')
    code = request.form.get('code')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('INSERT INTO classrooms (name, code) VALUES (%s, %s)',
                         (name, code))
            conn.commit()
    except Exception as e:
        print(f"Error adding classroom: {e}")
    return redirect('/admin?tab=classrooms')
@app.route('/admin/delete_classroom/<int:classroom_id>')
@admin_required
def admin_delete_classroom(classroom_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            
            # Check if classroom has students
            cursor.execute('SELECT COUNT(*) FROM students WHERE classroom_id = %s', (classroom_id,))
            student_count = cursor.fetchone()[0]
            
            if student_count > 0:
                # Don't delete, redirect with error message
                return redirect(f'/admin?tab=classrooms&error=Cannot delete classroom with {student_count} students. Remove students first!')
            
            # Safe to delete - no students
            cursor.execute('DELETE FROM classrooms WHERE id = %s', (classroom_id,))
            conn.commit()
            print(f"✅ Classroom {classroom_id} deleted")
            
    except Exception as e:
        print(f"Error deleting classroom: {e}")
    return redirect('/admin?tab=classrooms')

@app.route('/admin/add_student', methods=['POST'])
@admin_required
def admin_add_student():
    student_id = request.form.get('student_id')
    password = request.form.get('password')
    name = request.form.get('name')
    classroom_id = request.form.get('classroom_id')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            cursor.execute('INSERT INTO students (student_id, password_hash, name, classroom_id, is_pre_registered) VALUES (%s, %s, %s, %s, %s)',
                         (student_id, hashed, name, classroom_id, True))
            conn.commit()
    except Exception as e:
        print(f"Error adding student: {e}")
    return redirect('/admin?tab=students')
 
@app.route('/admin/delete_student/<int:student_id>')
@admin_required
def admin_delete_student(student_id):
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            # Get student_id text first
            cursor.execute('SELECT student_id FROM students WHERE id = %s', (student_id,))
            row = cursor.fetchone()
            if row:
                student_id_text = row[0]
                # Delete versions first
                cursor.execute('''DELETE FROM versions WHERE session_id IN 
                                (SELECT id FROM sessions WHERE student_id = %s)''', 
                                (student_id_text,))
                # Delete session
                cursor.execute('DELETE FROM sessions WHERE student_id = %s', (student_id_text,))
                # Now delete student
                cursor.execute('DELETE FROM students WHERE id = %s', (student_id,))
                conn.commit()
    except Exception as e:
        print(f"Error deleting student: {e}")
    return redirect('/admin?tab=students')

@app.route('/admin/change_password', methods=['POST'])
@admin_required
def admin_change_password():
    student_id = request.form.get('student_id')
    new_password = request.form.get('new_password')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            hashed = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            cursor.execute('UPDATE students SET password_hash = %s WHERE student_id = %s',
                         (hashed, student_id))
            conn.commit()
    except Exception as e:
        print(f"Error changing password: {e}")
    return redirect('/admin?tab=password')

@app.route("/api/teacher/run_student_code", methods=["POST"])
@login_required("teacher")
def teacher_run_student_code():

    try:
        raw_data = request.get_data(as_text=True)
        payload = json.loads(raw_data) if raw_data else {}
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON"}), 400
    
    student_id = payload.get("student_id", "")
    language = payload.get("language", "python")
    code = payload.get("code", "")
    
    # Verify student belongs to teacher's classroom
    classroom_id = session.get("classroom_id")
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT id FROM students WHERE LOWER(student_id) = LOWER(%s) AND classroom_id = %s',
                          (student_id, classroom_id))
            if not cursor.fetchone():
                return jsonify({"error": "Unauthorized"}), 403
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    
    if language not in SUPPORTED_LANGUAGES:
        return jsonify({"error": f"Unsupported language: {language}"}), 400
    
    stdin_text = payload.get("stdin") or ""
    if not isinstance(stdin_text, str) or len(stdin_text.encode("utf-8")) > MAX_STDIN_BYTES:
        return jsonify({"error": "Program input is too long."}), 400
    output, error, return_code = execute_code(language, code, stdin_text)
    return jsonify({"output": output, "error": error, "return_code": return_code})

@app.route('/admin/change_teacher_password', methods=['POST'])
@admin_required
def admin_change_teacher_password():
    teacher_id = request.form.get('teacher_id')
    new_password = request.form.get('new_password')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            hashed = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            cursor.execute('UPDATE teachers SET password_hash = %s WHERE id = %s',
                         (hashed, teacher_id))
            conn.commit()
    except Exception as e:
        print(f"Error changing teacher password: {e}")
    return redirect('/admin?tab=password')


@app.route('/admin/edit_teacher', methods=['POST'])
@admin_required
def admin_edit_teacher():
    teacher_id = request.form.get('teacher_id')
    username = request.form.get('username', '').strip()
    display_name = request.form.get('display_name', '').strip()
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE teachers SET username = %s, display_name = %s WHERE id = %s',
                          (username, display_name, teacher_id))
            conn.commit()
    except Exception as e:
        print(f"Error editing teacher: {e}")
    return redirect('/admin?tab=teachers')


@app.route('/admin/move_student', methods=['POST'])
@admin_required
def admin_move_student():
    student_id = request.form.get('student_id')
    classroom_id = request.form.get('classroom_id')
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE students SET classroom_id = %s WHERE id = %s',
                          (classroom_id, student_id))
            conn.commit()
    except Exception as e:
        print(f"Error moving student: {e}")
    return redirect('/admin?tab=students')

if __name__ == "__main__":
    local_ip = get_local_ip()
    port = int(os.getenv('FLASK_PORT', 5001))
    
    print("\n" + "=" * 70)
    print("  🖥️  OFFLINE LAB MONITOR - Starting Server")
    print("=" * 70)
    print(f"\n  📍 Local Access:     http://127.0.0.1:{port}")
    print(f"  📍 Network Access:   http://{local_ip}:{port}")
    print(f"\n  👨‍🏫 Teacher Login:    teacher / teach123")
    print(f"  👨‍🎓 Student Login:    Use pre-registered Student ID / Password")
    print(f"\n  📁 Templates Folder: {TEMPLATE_DIR}")
    print(f"  💾 Submissions:      {SUBMISSIONS_DIR}")
    print("\n  ⚠️  If pages appear empty, check that templates folder has HTML files!")
    print(f"  🧪 Test server at:   http://127.0.0.1:{port}/test")
    print("\n" + "=" * 70)
    print("  Press Ctrl+C to stop")
    print("=" * 70 + "\n")
    
    ensure_storage()
    socketio.run(app, host="0.0.0.0", port=port, debug=False, allow_unsafe_werkzeug=True)


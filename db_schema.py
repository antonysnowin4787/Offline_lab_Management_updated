"""Database schema for the Offline Lab Management System.

init_db() is the single place that creates and upgrades the tables.
It is safe to run on every start: it only creates what is missing and
never deletes or changes existing data.

Used by app.py (on startup) and setup_db.py (before inserting sample data).
"""

# Tables, in dependency order (a table appears after the tables it references).
TABLES = [
    '''CREATE TABLE IF NOT EXISTS teachers (
        id SERIAL PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL,
        is_admin BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''',

    '''CREATE TABLE IF NOT EXISTS classrooms (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        code TEXT UNIQUE NOT NULL,
        exam_mode BOOLEAN DEFAULT FALSE,
        registration_locked BOOLEAN DEFAULT FALSE,
        teacher_id INTEGER REFERENCES teachers(id) ON DELETE SET NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''',

    '''CREATE TABLE IF NOT EXISTS students (
        id SERIAL PRIMARY KEY,
        student_id TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        name TEXT NOT NULL,
        classroom_id INTEGER REFERENCES classrooms(id),
        is_pre_registered BOOLEAN DEFAULT FALSE,
        is_logged_in BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''',

    '''CREATE TABLE IF NOT EXISTS sessions (
        id SERIAL PRIMARY KEY,
        student_id TEXT UNIQUE NOT NULL REFERENCES students(student_id),
        status TEXT DEFAULT 'idle',
        language TEXT DEFAULT 'python',
        code TEXT DEFAULT '',
        locked BOOLEAN DEFAULT FALSE,
        verified BOOLEAN DEFAULT FALSE,
        verified_at TIMESTAMP,
        verified_by TEXT,
        last_active TIMESTAMP,
        last_saved TIMESTAMP,
        last_snapshot_at TIMESTAMP,
        warning_count INTEGER DEFAULT 0,
        tab_switches INTEGER DEFAULT 0,
        current_file TEXT,
        exam_mode TEXT DEFAULT 'default',
        active_socket_id TEXT,
        online_status TEXT DEFAULT 'offline',
        copy_attempts INTEGER DEFAULT 0,
        paste_attempts INTEGER DEFAULT 0,
        devtools_attempts INTEGER DEFAULT 0,
        fullscreen_exits INTEGER DEFAULT 0,
        last_run_at TIMESTAMP,
        last_run_exit INTEGER,
        last_run_stdin TEXT,
        last_run_stdout TEXT,
        last_run_stderr TEXT)''',

    '''CREATE TABLE IF NOT EXISTS versions (
        id SERIAL PRIMARY KEY,
        session_id INTEGER NOT NULL REFERENCES sessions(id),
        version INTEGER NOT NULL,
        filename TEXT NOT NULL,
        saved_at TIMESTAMP NOT NULL,
        reason TEXT DEFAULT 'autosave',
        language TEXT NOT NULL,
        code TEXT NOT NULL)''',

    # Teacher announcements. student_id NULL = whole classroom.
    '''CREATE TABLE IF NOT EXISTS announcements (
        id SERIAL PRIMARY KEY,
        classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
        student_id TEXT REFERENCES students(student_id) ON DELETE CASCADE,
        teacher_name TEXT NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''',

    # Who clicked "Got it" on which announcement
    '''CREATE TABLE IF NOT EXISTS announcement_reads (
        announcement_id INTEGER NOT NULL REFERENCES announcements(id) ON DELETE CASCADE,
        student_id TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
        seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (announcement_id, student_id))''',
]

# Upgrades for databases created by older versions of the app, which lacked
# these columns even though the code uses them. ADD COLUMN IF NOT EXISTS
# makes each one a no-op when the column is already there.
MIGRATIONS = [
    "ALTER TABLE students ADD COLUMN IF NOT EXISTS is_logged_in BOOLEAN DEFAULT FALSE",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS online_status TEXT DEFAULT 'offline'",
    "ALTER TABLE classrooms ADD COLUMN IF NOT EXISTS teacher_id INTEGER "
    "REFERENCES teachers(id) ON DELETE SET NULL",
    # Per-type violation counters shown on the teacher dashboard
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS copy_attempts INTEGER DEFAULT 0",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS paste_attempts INTEGER DEFAULT 0",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS devtools_attempts INTEGER DEFAULT 0",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS fullscreen_exits INTEGER DEFAULT 0",
    # The student's most recent Run, shown to the teacher
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_run_at TIMESTAMP",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_run_exit INTEGER",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_run_stdin TEXT",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_run_stdout TEXT",
    "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_run_stderr TEXT",
]

# What the student page reports -> the counter column it increments.
# Shared by app.py so the list of tracked violations lives in one place.
VIOLATION_COLUMNS = {
    "tab_switched": "tab_switches",
    "copy_attempt": "copy_attempts",
    "cut_attempt": "copy_attempts",
    "paste_attempt": "paste_attempts",
    "devtools_attempt": "devtools_attempts",
    "warning_windowed": "fullscreen_exits",
}
COUNTER_COLUMNS = ["tab_switches", "copy_attempts", "paste_attempts",
                   "devtools_attempts", "fullscreen_exits"]

INDEXES = [
    'CREATE INDEX IF NOT EXISTS idx_versions_session_version ON versions(session_id, version)',
    'CREATE INDEX IF NOT EXISTS idx_versions_session_saved_at ON versions(session_id, saved_at)',
    'CREATE INDEX IF NOT EXISTS idx_sessions_student ON sessions(student_id)',
    'CREATE INDEX IF NOT EXISTS idx_sessions_active_socket ON sessions(active_socket_id)',
    'CREATE INDEX IF NOT EXISTS idx_students_classroom ON students(classroom_id)',
    'CREATE INDEX IF NOT EXISTS idx_announcements_classroom ON announcements(classroom_id, created_at)',
]


def init_db(conn):
    """Create missing tables, columns and indexes, then commit.

    `conn` is an open psycopg2 connection. Raises on failure, after
    rolling back, so nothing is left half-applied.
    """
    cursor = conn.cursor()
    try:
        for statement in TABLES + MIGRATIONS + INDEXES:
            cursor.execute(statement)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()

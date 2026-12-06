"""Shared setup for the tests.

The tests use the real database from .env, but only their own throwaway data:
two classrooms (ZZTEST1, ZZTEST2), one teacher each and a few students, all
named "zztest...". It is created at the start and deleted at the end (and any
leftovers from an interrupted run are deleted first). Real classes are never
touched.

Saved files go to a temporary home folder, not ~/lab_submissions.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Must happen before the app is imported: it picks its submissions folder from the home folder.
TEST_HOME = tempfile.mkdtemp(prefix="labtest_home_")
os.environ["USERPROFILE"] = TEST_HOME
os.environ["HOME"] = TEST_HOME
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import app as lab  # noqa: E402

PASSWORD = "zz-test-pass-1"
CLASSES = {
    "ZZTEST1": {"teacher": "zztest_teacher1", "students": ["zztest1-01", "zztest1-02", "zztest1-03"]},
    "ZZTEST2": {"teacher": "zztest_teacher2", "students": ["zztest2-01"]},
}
_created = False
classroom_ids = {}


def _cleanup():
    with lab.get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM classrooms WHERE code IN %s", (tuple(CLASSES),))
        ids = [row[0] for row in cur.fetchall()]
        if ids:
            cur.execute("DELETE FROM announcements WHERE classroom_id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM announcement_reads WHERE student_id LIKE 'zztest%%'")
        cur.execute("DELETE FROM versions WHERE session_id IN (SELECT id FROM sessions WHERE student_id LIKE 'zztest%%')")
        cur.execute("DELETE FROM sessions WHERE student_id LIKE 'zztest%%'")
        cur.execute("DELETE FROM students WHERE student_id LIKE 'zztest%%'")
        cur.execute("DELETE FROM classrooms WHERE code IN %s", (tuple(CLASSES),))
        cur.execute("DELETE FROM teachers WHERE username LIKE 'zztest%%'")
        conn.commit()
    for ids in lab.active_teachers.values():
        ids.clear()


def ensure_fixture():
    """Create the test classrooms once per test run."""
    global _created
    if _created:
        return
    lab.ensure_storage()
    _cleanup()
    pw_hash = lab.hash_password(PASSWORD)
    with lab.get_db() as conn:
        cur = conn.cursor()
        for code, spec in CLASSES.items():
            cur.execute("INSERT INTO teachers (username, password_hash, display_name) VALUES (%s, %s, %s) RETURNING id",
                        (spec["teacher"], pw_hash, f"Test {spec['teacher']}"))
            teacher_id = cur.fetchone()[0]
            cur.execute("INSERT INTO classrooms (name, code, teacher_id) VALUES (%s, %s, %s) RETURNING id",
                        (f"Test {code}", code, teacher_id))
            classroom_ids[code] = cur.fetchone()[0]
            for sid in spec["students"]:
                cur.execute("""INSERT INTO students (student_id, password_hash, name, classroom_id, is_pre_registered)
                               VALUES (%s, %s, %s, %s, TRUE)""", (sid, pw_hash, f"Student {sid}", classroom_ids[code]))
        conn.commit()
    _created = True
    atexit.register(_teardown)


def _teardown():
    try:
        _cleanup()
    finally:
        shutil.rmtree(TEST_HOME, ignore_errors=True)


def login_teacher(code="ZZTEST1"):
    """A logged-in HTTP client for the teacher of that classroom."""
    ensure_fixture()
    client = lab.app.test_client()
    r = client.post("/login/teacher", data={"username": CLASSES[code]["teacher"], "password": PASSWORD,
                                            "classroom_code": code})
    assert r.headers.get("Location", "").endswith("/teacher"), "teacher login failed"
    return client


def login_student(student_id, code=None):
    ensure_fixture()
    code = code or ("ZZTEST1" if student_id.lower().startswith("zztest1") else "ZZTEST2")
    client = lab.app.test_client()
    r = client.post("/login/student", data={"student_id": student_id, "password": PASSWORD,
                                            "classroom_code": code})
    assert "/student/portal" in r.headers.get("Location", ""), f"student login failed for {student_id}"
    return client


def socket_for(http_client):
    """A Socket.IO test client that shares the HTTP client's login."""
    return lab.socketio.test_client(lab.app, flask_test_client=http_client)


def events(sock, name):
    return [e["args"][0] if e["args"] else None for e in sock.get_received() if e["name"] == name]


def db_value(sql, params=()):
    with lab.get_db() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        row = cur.fetchone()
        return row[0] if row else None

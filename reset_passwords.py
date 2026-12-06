"""Seed / reset the lab accounts.

    python reset_passwords.py              # create or reset the standard lab setup (below)
    python reset_passwords.py --reset-all  # set ONE new password for every teacher and student

Standard lab setup (safe to run again; existing accounts just get their
password reset, nothing is deleted):
    Classrooms : A1, A2, A3, A4
    Teachers   : teacher1..teacher4 (one per classroom), password teach123
    Students   : a1-01..a1-20, a2-01..a2-20, a3-01..a3-20, a4-01..a4-20, password 12345

These are TEST passwords. Change them before real use.
"""
import sys
import os

import bcrypt
import psycopg2
from dotenv import load_dotenv

from db_schema import init_db

load_dotenv()
DATABASE_URL = os.getenv('DATABASE_URL', '')
if not DATABASE_URL:
    sys.exit("❌ DATABASE_URL is missing in .env (see README).")

SECTIONS = ['A1', 'A2', 'A3', 'A4']
STUDENTS_PER_SECTION = 20
TEACHER_PASSWORD = 'teach123'
STUDENT_PASSWORD = '12345'


def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def seed_lab():
    conn = psycopg2.connect(DATABASE_URL)
    init_db(conn)  # make sure all tables/columns exist
    cursor = conn.cursor()

    # Hash each test password once and reuse it: bcrypt is slow on purpose,
    # and hashing 84 times would take many seconds.
    teacher_hash = hash_password(TEACHER_PASSWORD)
    student_hash = hash_password(STUDENT_PASSWORD)
    created = {'classrooms': 0, 'teachers': 0, 'students': 0}
    reset = {'teachers': 0, 'students': 0}

    try:
        for number, code in enumerate(SECTIONS, start=1):
            # --- Teacher for this section ---
            username = f'teacher{number}'
            cursor.execute('SELECT id FROM teachers WHERE username = %s', (username,))
            row = cursor.fetchone()
            if row:
                teacher_id = row[0]
                cursor.execute('UPDATE teachers SET password_hash = %s WHERE id = %s',
                               (teacher_hash, teacher_id))
                reset['teachers'] += 1
            else:
                cursor.execute('''INSERT INTO teachers (username, password_hash, display_name, is_admin)
                                  VALUES (%s, %s, %s, FALSE) RETURNING id''',
                               (username, teacher_hash, f'Teacher {code}'))
                teacher_id = cursor.fetchone()[0]
                created['teachers'] += 1

            # --- Classroom (reuse it if the code already exists) ---
            cursor.execute('SELECT id FROM classrooms WHERE code = %s', (code,))
            row = cursor.fetchone()
            if row:
                classroom_id = row[0]
            else:
                cursor.execute('INSERT INTO classrooms (name, code) VALUES (%s, %s) RETURNING id',
                               (code, code))
                classroom_id = cursor.fetchone()[0]
                created['classrooms'] += 1
            cursor.execute('UPDATE classrooms SET teacher_id = %s WHERE id = %s',
                           (teacher_id, classroom_id))

            # --- Students ---
            for n in range(1, STUDENTS_PER_SECTION + 1):
                student_id = f'{code.lower()}-{n:02d}'
                name = f'Student {code}-{n:02d}'
                cursor.execute('SELECT 1 FROM students WHERE student_id = %s', (student_id,))
                if cursor.fetchone():
                    # Reset password, put back in the right classroom, clear stuck logins
                    cursor.execute('''UPDATE students SET password_hash = %s, classroom_id = %s,
                                      is_pre_registered = TRUE, is_logged_in = FALSE
                                      WHERE student_id = %s''',
                                   (student_hash, classroom_id, student_id))
                    reset['students'] += 1
                else:
                    cursor.execute('''INSERT INTO students
                                      (student_id, password_hash, name, classroom_id, is_pre_registered)
                                      VALUES (%s, %s, %s, %s, TRUE)''',
                                   (student_id, student_hash, name, classroom_id))
                    created['students'] += 1

            print(f'✅ {code}: teacher {username}, students {code.lower()}-01 .. '
                  f'{code.lower()}-{STUDENTS_PER_SECTION:02d}')

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

    print(f"\nCreated: {created['classrooms']} classrooms, {created['teachers']} teachers, "
          f"{created['students']} students")
    print(f"Reset:   {reset['teachers']} teachers, {reset['students']} students")
    print(f'Teacher password: {TEACHER_PASSWORD}   Student password: {STUDENT_PASSWORD}')


def reset_all_passwords():
    new_password = input("Enter new password for ALL teachers and students: ").strip()
    if not new_password:
        print("❌ Password cannot be empty. Aborting.")
        return

    confirm = input("Confirm new password: ").strip()
    if new_password != confirm:
        print("❌ Passwords do not match. Aborting.")
        return

    conn = psycopg2.connect(DATABASE_URL)
    cursor = conn.cursor()
    hashed = hash_password(new_password)

    cursor.execute('UPDATE teachers SET password_hash = %s', (hashed,))
    print(f"✅ Teachers reset: {cursor.rowcount}")
    cursor.execute('UPDATE students SET password_hash = %s', (hashed,))
    print(f"✅ Students reset: {cursor.rowcount}")

    conn.commit()
    cursor.close()
    conn.close()
    print("\n✅ All passwords reset successfully to the new password.")


if __name__ == '__main__':
    if '--reset-all' in sys.argv:
        reset_all_passwords()
    else:
        seed_lab()

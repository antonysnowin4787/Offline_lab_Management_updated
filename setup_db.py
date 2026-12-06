import bcrypt
import psycopg2
from dotenv import load_dotenv
import os
from db_schema import init_db

load_dotenv()
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://labuser:labpass123@localhost:5432/lab_monitor')

def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def setup():
    conn = psycopg2.connect(DATABASE_URL)

    # Make sure every table and column exists (works on an empty database)
    init_db(conn)
    print("✅ Database tables ready")

    cursor = conn.cursor()
    print("Setting up sample data...")

    # Add sample teachers
    teachers = [
    ('admin', 'admin123', 'Admin User', True), # Admin account
    ('teacher', '12345', 'Default Teacher', False), # Default teacher
    ('annie', '12345', 'Annie Smith', False),
    ('john', '12345', 'John Doe', False),
    ]
    for username, password, display_name, is_admin in teachers:
            cursor.execute('SELECT COUNT(*) FROM teachers WHERE username = %s', (username,))
            if cursor.fetchone()[0] == 0:
                cursor.execute('''INSERT INTO teachers (username, password_hash, display_name, is_admin)
                                VALUES (%s, %s, %s, %s)''',
                                (username, hash_password(password), display_name, is_admin))
                role = "Admin" if is_admin else "Teacher"
                print(f"✅ {role} added: {username} / {password}")

    # Add sample classrooms
    classrooms = [
        ('A2', 'A2'),
        ('B4', 'B4'),
    ]
    for name, code in classrooms:
        cursor.execute('SELECT COUNT(*) FROM classrooms WHERE code = %s', (code,))
        if cursor.fetchone()[0] == 0:
            cursor.execute('INSERT INTO classrooms (name, code) VALUES (%s, %s)', (name, code))
            print(f"✅ Classroom added: {name}")

    # Get classroom IDs
    cursor.execute('SELECT id FROM classrooms WHERE code = %s', ('A2',))
    a2_id = cursor.fetchone()[0]
    cursor.execute('SELECT id FROM classrooms WHERE code = %s', ('B4',))
    b4_id = cursor.fetchone()[0]

    # Add sample students
    students = [
    ('student1', '12345', 'Student One', a2_id),
    ('student2', '12345', 'Student Two', a2_id),
    ('student3', '12345', 'Student Three', b4_id),
    ('student4', '12345', 'Student Four', b4_id),
    ]
    for student_id, password, name, classroom_id in students:
        cursor.execute('SELECT COUNT(*) FROM students WHERE student_id = %s', (student_id,))
        if cursor.fetchone()[0] == 0:
            cursor.execute('''INSERT INTO students (student_id, password_hash, name, classroom_id, is_pre_registered)
                            VALUES (%s, %s, %s, %s, %s)''',
                            (student_id, hash_password(password), name, classroom_id, True))
            print(f"✅ Student added: {student_id} / {password}")

    conn.commit()
    cursor.close()
    conn.close()
    print("\n✅ Setup complete! Run python app.py to start.")

if __name__ == '__main__':
    setup()
import bcrypt
import psycopg2
from dotenv import load_dotenv
import os

load_dotenv()
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://labuser:labpass123@localhost:5432/lab_monitor')

def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def reset_passwords():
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

    # Reset all teachers
    cursor.execute('SELECT username FROM teachers')
    teachers = cursor.fetchall()
    for (username,) in teachers:
        cursor.execute('UPDATE teachers SET password_hash = %s WHERE username = %s', (hashed, username))
        print(f"✅ Teacher reset: {username}")

    # Reset all students
    cursor.execute('SELECT student_id FROM students')
    students = cursor.fetchall()
    for (student_id,) in students:
        cursor.execute('UPDATE students SET password_hash = %s WHERE student_id = %s', (hashed, student_id))
        print(f"✅ Student reset: {student_id}")

    conn.commit()
    cursor.close()
    conn.close()
    print(f"\n✅ All passwords reset successfully to the new password.")

if __name__ == '__main__':
    reset_passwords()
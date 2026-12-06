"""First-time setup: create all tables and the standard test lab.

    python setup_db.py

Same as `python reset_passwords.py`: classrooms A1-A4, teachers
teacher1-teacher4 (password teach123), students a1-01 .. a4-20
(password 12345). Safe to run again. Change these passwords before real use.
"""
from reset_passwords import seed_lab

if __name__ == '__main__':
    seed_lab()
    print("\n✅ Setup complete! Run python app.py to start.")

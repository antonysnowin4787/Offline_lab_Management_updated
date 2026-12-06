# Lab Monitoring System — Setup Guide

## Requirements
- Python 3.10+
- PostgreSQL
- gcc/g++ (for C and C++ code execution)
- Java JDK (for Java code execution)

## Setup Steps

### 1. Install Python packages
Open terminal in project folder and run:
```
pip install -r requirements.txt
```
If it shows errors, try:
```
pip install -r requirements.txt --break-system-packages
```

### 2. Setup PostgreSQL
Open SQL Shell (psql), login as postgres user and run these one by one:
```sql
CREATE USER labuser WITH PASSWORD 'labpass123';
CREATE DATABASE lab_monitor OWNER labuser;
```

### 3. Generate a Secret Key
You need a unique secret key for your machine. Run this in your terminal:
```
python -c "import secrets; print(secrets.token_hex(32))"
```
Copy the output — you'll use it as your `SECRET_KEY` in the next step.

### 4. Create .env file
Create a new file called `.env` in the project root folder. Use the format below and paste your generated secret key:
```
SECRET_KEY="replace_with_your_generated_key"
DATABASE_URL=postgresql://labuser:labpass123@localhost:5432/lab_monitor
FLASK_ENV=production
FLASK_PORT=5001
```
> ⚠️ Never share your `.env` file. Each machine should have its own unique `SECRET_KEY`.

### 5. Setup sample data
```
python setup_db.py
```

### 6. Run the app
```
python app.py
```

### 7. Open in browser
- **Admin:** http://127.0.0.1:5001/admin/login
- **Teacher:** http://YOUR_IP:5001
- **Student:** http://YOUR_IP:5001

---

## Default Credentials
| Role | Username | Password | Extra |
|------|----------|----------|-------|
| Admin | admin | admin123 | Only accessible from server machine |
| Teacher | teacher | 12345 | Classroom code: A2 or B4 |
| Teacher | annie | 12345 | Classroom code: A2 |
| Teacher | john | 12345 | Classroom code: B4 |
| Student | student1 | 12345 | Classroom: A2 |
| Student | student2 | 12345 | Classroom: A2 |
| Student | student3 | 12345 | Classroom: B4 |
| Student | student4 | 12345 | Classroom: B4 |

---

## Notes
- Admin panel only accessible from the server machine
- All computers must be on the same network
- Keep the server running during the entire lab session
- Your IP shows up in terminal when you run app.py

---

## ✅ Pros
- Works completely offline — no internet needed
- Students cannot copy paste code
- Teacher can monitor all students in real time
- Teacher can run and verify student code
- Pre-registered students only — no random joins
- Each student gets a unique session
- Code versioning — every save is tracked
- Supports Python, C, C++, Java
- Duplicate login prevention
- Admin panel for easy management
- Classroom based access control

## ❌ Cons / Limitations
- tkinter not supported (GUI apps cant run on server)
- matplotlib graphs not supported (no display on server)
- MongoDB code cant be executed (needs local MongoDB)
- Requires all computers on same network
- Server must stay on during entire lab session
- If server crashes all active sessions are lost
- No internet access means no pip install during session

---

## Troubleshooting
- **App hangs on startup** — make sure PostgreSQL is running
- **Database error** — check labuser credentials in .env
- **Students not loading** — make sure students are pre-registered in admin panel
- **Can't access admin** — admin only works on server machine (127.0.0.1)
- **Student can't login** — check classroom code matches their assigned classroom

---

Admin Panel: http://127.0.0.1:5001/admin/login
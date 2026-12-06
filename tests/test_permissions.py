"""A teacher can only see and change their own classroom; students only themselves."""
import io
import json
import unittest
import zipfile

from tests.helpers import lab, ensure_fixture, classroom_ids, db_value, login_student, login_teacher


class TeacherStaysInOwnClassroom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_fixture()
        cls.t1 = login_teacher("ZZTEST1")

    @classmethod
    def tearDownClass(cls):
        cls.t1.get("/logout")

    def test_can_read_own_students_code(self):
        self.assertEqual(self.t1.get("/api/student/zztest1-01/code").status_code, 200)

    def test_cannot_read_other_classrooms_code(self):
        self.assertEqual(self.t1.get("/api/student/zztest2-01/code").status_code, 404)

    def test_cannot_list_other_classroom(self):
        other = classroom_ids["ZZTEST2"]
        self.assertEqual(self.t1.get(f"/api/classroom/{other}/students").status_code, 403)

    def test_cannot_reset_student_in_other_classroom(self):
        self.assertEqual(self.t1.post("/api/student/zztest2-01/reset").status_code, 404)

    def test_reset_class_only_touches_own_classroom(self):
        with lab.get_db() as conn:
            conn.cursor().execute("""INSERT INTO sessions (student_id, warning_count) VALUES ('zztest2-01', 7)
                                     ON CONFLICT (student_id) DO UPDATE SET warning_count = 7""")
            conn.commit()
        self.assertEqual(self.t1.post("/api/clear-all").status_code, 200)
        self.assertEqual(db_value("SELECT warning_count FROM sessions WHERE student_id = 'zztest2-01'"), 7)

    def test_cannot_run_other_classrooms_code(self):
        r = self.t1.post("/api/teacher/run_student_code", data=json.dumps(
            {"student_id": "zztest2-01", "language": "python", "code": "print(1)"}))
        self.assertEqual(r.status_code, 403)

    def test_exam_mode_only_changes_own_classroom(self):
        r = self.t1.post("/api/exam-mode", data=json.dumps(
            {"enable": True, "classroom_id": classroom_ids["ZZTEST2"]}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(db_value("SELECT exam_mode FROM classrooms WHERE id = %s", (classroom_ids["ZZTEST1"],)))
        self.assertFalse(db_value("SELECT exam_mode FROM classrooms WHERE id = %s", (classroom_ids["ZZTEST2"],)))
        self.t1.post("/api/exam-mode", data=json.dumps({"enable": False}), content_type="application/json")

    def test_csv_import_cannot_take_students_from_other_classroom(self):
        csv = "student_id,name,password\nzztest2-01,Stolen,x\nzztest1-99,New Student,pw\n"
        r = self.t1.post("/api/students/import", data={
            "file": (io.BytesIO(csv.encode()), "list.csv"), "classroom_id": classroom_ids["ZZTEST2"]})
        body = r.get_json()
        self.assertEqual(body["imported"], 1, body)
        self.assertTrue(any("zztest2-01" in e for e in body["errors"]), body)
        self.assertEqual(db_value("SELECT classroom_id FROM students WHERE student_id = 'zztest2-01'"),
                         classroom_ids["ZZTEST2"])
        self.assertEqual(db_value("SELECT classroom_id FROM students WHERE student_id = 'zztest1-99'"),
                         classroom_ids["ZZTEST1"])

    def test_export_contains_only_own_classroom(self):
        for sid in ("zztest1-01", "zztest2-01"):
            folder = lab.student_dir(sid)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "main.py").write_text(f"# {sid}\n", encoding="utf-8")
        r = self.t1.post("/api/export/submissions", data=json.dumps({"classroom_id": classroom_ids["ZZTEST2"]}))
        self.assertEqual(r.status_code, 200)
        names = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
        self.assertTrue(any("zztest1-01" in n for n in names), names)
        self.assertFalse(any("zztest2-01" in n for n in names), names)


class StudentStaysInOwnSession(unittest.TestCase):
    def test_cannot_run_code_as_another_student(self):
        client = login_student("zztest1-02")
        r = client.post("/run", json={"student_id": "zztest1-01", "language": "python", "code": "print(1)"})
        self.assertEqual(r.status_code, 403)
        client.get("/logout")

    def test_cannot_read_another_students_classroom(self):
        client = login_student("zztest1-02")
        self.assertEqual(client.get("/api/student/zztest1-01/classroom").status_code, 403)
        client.get("/logout")


if __name__ == "__main__":
    unittest.main()

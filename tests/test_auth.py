"""Logging in and out."""
import unittest

from tests.helpers import lab, ensure_fixture, PASSWORD, login_student, login_teacher


def post_student_login(student_id, password=PASSWORD, code="ZZTEST1"):
    client = lab.app.test_client()
    r = client.post("/login/student", data={"student_id": student_id, "password": password, "classroom_code": code})
    return client, r.headers.get("Location", "")


class StudentLogin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_fixture()

    def tearDown(self):
        lab.app.test_client()  # nothing shared between tests
        with lab.get_db() as conn:
            conn.cursor().execute("UPDATE students SET is_logged_in = FALSE WHERE student_id LIKE 'zztest%'")
            conn.commit()

    def test_student_id_is_case_insensitive(self):
        client, location = post_student_login("ZZTEST1-02")
        self.assertIn("/student/portal", location)
        client.get("/logout")

    def test_classroom_code_is_case_insensitive(self):
        client, location = post_student_login("zztest1-02", code="zztest1")
        self.assertIn("/student/portal", location)
        client.get("/logout")

    def test_wrong_password_is_refused(self):
        _, location = post_student_login("zztest1-02", password="wrong")
        self.assertNotIn("/student/portal", location)

    def test_other_classroom_code_is_refused(self):
        _, location = post_student_login("zztest1-02", code="ZZTEST2")
        self.assertNotIn("/student/portal", location)

    def test_logout_ends_the_session(self):
        client = login_student("zztest1-02")
        client.get("/logout")
        r = client.get("/student/workspace")
        self.assertEqual(r.status_code, 302)


class TeacherLogin(unittest.TestCase):
    def test_teacher_reaches_dashboard(self):
        client = login_teacher("ZZTEST1")
        self.assertEqual(client.get("/teacher").status_code, 200)
        client.get("/logout")

    def test_wrong_teacher_password_is_refused(self):
        ensure_fixture()
        client = lab.app.test_client()
        r = client.post("/login/teacher", data={"username": "zztest_teacher1", "password": "wrong",
                                                "classroom_code": "ZZTEST1"})
        self.assertFalse(r.headers.get("Location", "").endswith("/teacher"))

    def test_student_cannot_open_teacher_pages(self):
        client = login_student("zztest1-03")
        self.assertEqual(client.get("/teacher").status_code, 302)
        self.assertEqual(client.post("/api/clear-all").status_code, 302)
        client.get("/logout")


class AdminLogin(unittest.TestCase):
    def test_admin_page_only_from_server_computer(self):
        client = lab.app.test_client()
        r = client.get("/admin/login", environ_base={"REMOTE_ADDR": "192.168.1.50"})
        self.assertEqual(r.status_code, 404)

    def test_wrong_admin_password_is_refused(self):
        client = lab.app.test_client()
        r = client.post("/admin/login", data={"username": "admin", "password": "definitely-wrong"})
        self.assertNotEqual(r.headers.get("Location", ""), "/admin")
        self.assertEqual(client.get("/admin").status_code, 302)

    def test_no_built_in_admin_password(self):
        client = lab.app.test_client()
        client.post("/admin/login", data={"username": "admin", "password": "admin123"})
        self.assertEqual(client.get("/admin").status_code, 302, "admin123 must not work")


if __name__ == "__main__":
    unittest.main()

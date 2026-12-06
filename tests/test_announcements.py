"""Teacher announcements and per-classroom live updates."""
import unittest

from tests.helpers import (lab, classroom_ids, db_value, ensure_fixture, events, login_student,
                           login_teacher, socket_for)


class Announcements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_fixture()
        cls.h_t1, cls.h_t2 = login_teacher("ZZTEST1"), login_teacher("ZZTEST2")
        cls.h_s1, cls.h_s2 = login_student("zztest1-01"), login_student("zztest1-02")
        cls.T1, cls.T2 = socket_for(cls.h_t1), socket_for(cls.h_t2)
        cls.S1, cls.S2 = socket_for(cls.h_s1), socket_for(cls.h_s2)
        cls.T1.emit("register_teacher")
        cls.T2.emit("register_teacher")
        cls.S1.emit("register_student", {})
        cls.S2.emit("register_student", {"student_id": "zztest1-01"})   # claims to be someone else
        cls.first_teacher_events = cls.T1.get_received()
        for s in (cls.T2, cls.S1, cls.S2):
            s.get_received()

    @classmethod
    def tearDownClass(cls):
        for s in (cls.T1, cls.T2, cls.S1, cls.S2):
            s.disconnect()
        for h in (cls.h_t1, cls.h_t2, cls.h_s1, cls.h_s2):
            h.get("/logout")

    def send(self, message, student_id=None):
        payload = {"message": message}
        if student_id:
            payload["student_id"] = student_id
        return self.T1.emit("send_announcement", payload, callback=True)

    def test_teacher_gets_list_on_connect(self):
        self.assertTrue(any(e["name"] == "announcements" for e in self.first_teacher_events))

    def test_live_updates_stay_in_classroom(self):
        lab._last_broadcast_time.clear()
        self.S1.emit("status_update", {"student_id": "zztest1-01", "status": "active"})
        to_t1 = events(self.T1, "teacher_state")
        to_t2 = events(self.T2, "teacher_state")
        self.assertTrue(any("zztest1-01" in (p or {}).get("students", {}) for p in to_t1))
        self.assertFalse(any(k.startswith("zztest1") for p in to_t2 for k in (p or {}).get("students", {})))

    def test_whole_class_message_reaches_everyone_as_plain_text(self):
        r = self.send("Save your work <b>now</b>")
        self.assertTrue(r["ok"], r)
        got1, got2 = events(self.S1, "announcement"), events(self.S2, "announcement")
        self.assertTrue(any(a["id"] == r["id"] and a["message"] == "Save your work <b>now</b>" for a in got1))
        self.assertTrue(any(a["id"] == r["id"] for a in got2))
        self.assertFalse(any(i["id"] == r["id"] for p in events(self.T2, "announcements") for i in p["items"]))

    def test_private_message_reaches_only_its_student(self):
        r = self.send("Only for zztest1-01", student_id="zztest1-01")
        self.assertTrue(any(a["id"] == r["id"] and a["private"] for a in events(self.S1, "announcement")))
        self.assertFalse(any(a["id"] == r["id"] for a in events(self.S2, "announcement")))

    def test_bad_messages_are_refused(self):
        self.assertFalse(self.send("   ")["ok"])
        self.assertFalse(self.send("x", student_id="zztest2-01")["ok"], "student of another class")
        self.assertFalse(self.S1.emit("send_announcement", {"message": "hi"}, callback=True)["ok"], "student sending")

    def test_seen_count_and_late_delivery(self):
        whole = self.send("Seen test")
        private = self.send("Private seen test", student_id="zztest1-01")
        self.T1.get_received()
        self.S1.emit("announcement_seen", {"id": whole["id"]})
        self.S1.emit("announcement_seen", {"id": whole["id"]})        # double click counts once
        self.S2.emit("announcement_seen", {"id": private["id"]})      # not theirs: ignored
        items = events(self.T1, "announcements")[-1]["items"]
        by_id = {i["id"]: i for i in items}
        class_size = db_value("SELECT COUNT(*) FROM students WHERE classroom_id = %s", (classroom_ids["ZZTEST1"],))
        self.assertEqual((by_id[whole["id"]]["seen"], by_id[whole["id"]]["total"]), (1, class_size))
        self.assertEqual(by_id[private["id"]]["seen"], 0)

        # zztest1-03 logs in afterwards and gets the class message, not the private one
        h3 = login_student("zztest1-03")
        s3 = socket_for(h3)
        s3.emit("register_student", {})
        got = [a["id"] for a in events(s3, "announcement")]
        self.assertIn(whole["id"], got)
        self.assertNotIn(private["id"], got)
        s3.disconnect()
        h3.get("/logout")

        # zztest1-01 reconnects: the one already seen does not come back
        again = socket_for(self.h_s1)
        again.emit("register_student", {})
        got = [a["id"] for a in events(again, "announcement")]
        self.assertNotIn(whole["id"], got)
        self.assertIn(private["id"], got)
        again.disconnect()


if __name__ == "__main__":
    unittest.main()

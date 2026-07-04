import json
import os
import sqlite3
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["TODO_DATA_DIR"] = str(Path(__file__).resolve().parent / "tmp_data")

import server  # noqa: E402


CN = timezone(timedelta(hours=8))


class PlanningReviewEndpointTests(unittest.TestCase):
    def setUp(self):
        self.old_db = server.DB
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        server.init_db(self.conn)
        server.migrate_db(self.conn)
        salt = b"6" * 16
        self.conn.execute(
            "INSERT INTO users(email, pw_salt, pw_hash, created_at) VALUES (?, ?, ?, ?)",
            ("me@example.com", salt, server.password_hash("password", salt), server._utc_now_iso()),
        )
        server.DB = self.conn
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = __import__("threading").Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]
        self.token = server.sign_token(
            {"uid": 1, "email": "me@example.com", "exp": int(time.time()) + 3600}
        )

    def tearDown(self):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()
        self.conn.close()
        server.DB = self.old_db

    def request(self, method, path, body=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"}
        payload = None if body is None else json.dumps(body)
        conn.request(method, path, body=payload, headers=headers)
        res = conn.getresponse()
        raw = res.read().decode("utf-8")
        data = json.loads(raw) if raw else {}
        conn.close()
        return res.status, data

    def test_natural_language_creates_todo_with_due_reminder_and_urgency(self):
        status, data = self.request(
            "POST",
            "/api/todos/natural",
            {"text": "明天下午 3 点提醒我交报告，非常紧急"},
        )

        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["todo"]["title"], "交报告")
        self.assertEqual(data["todo"]["urgency"], 3)
        self.assertEqual(data["todo"]["reminderMinutes"], 0)
        self.assertRegex(data["todo"]["dueAt"], r"T15:00:00\+08:00$")
        row = self.conn.execute("SELECT title, urgency, reminder_minutes, due_at FROM todos").fetchone()
        self.assertEqual(row["title"], "交报告")
        self.assertEqual(int(row["urgency"]), 3)
        self.assertEqual(int(row["reminder_minutes"]), 0)

    def test_planning_overview_groups_today_week_and_overdue(self):
        now = datetime(2026, 7, 4, 10, 0, tzinfo=CN)
        self._insert_todo("今天交付", "2026-07-04T18:00:00+08:00", urgency=2)
        self._insert_todo("本周复盘", "2026-07-05T12:00:00+08:00", urgency=1)
        self._insert_todo("已经逾期", "2026-07-03T12:00:00+08:00", urgency=3)

        status, data = self.request("GET", "/api/planning/overview?today=2026-07-04")

        self.assertEqual(status, 200)
        self.assertEqual(data["date"], "2026-07-04")
        self.assertEqual([t["title"] for t in data["today"]], ["今天交付"])
        self.assertEqual([t["title"] for t in data["overdue"]], ["已经逾期"])
        self.assertIn("本周复盘", [t["title"] for t in data["week"]])
        self.assertEqual(data["counts"]["today"], 1)
        self.assertEqual(data["counts"]["overdue"], 1)

    def test_bulk_postpone_moves_overdue_tasks_to_target_date(self):
        overdue_id = self._insert_todo("逾期方案", "2026-07-03T12:00:00+08:00", urgency=2)
        self._insert_todo("今天任务", "2026-07-04T12:00:00+08:00", urgency=1)

        status, data = self.request(
            "POST",
            "/api/todos/bulk-postpone",
            {"ids": [overdue_id], "date": "2026-07-06", "time": "18:30"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(data["updated"], 1)
        row = self.conn.execute("SELECT due_at FROM todos WHERE id = ?", (overdue_id,)).fetchone()
        self.assertEqual(row["due_at"], "2026-07-06T18:30:00+08:00")

        status, overview = self.request("GET", "/api/planning/overview?today=2026-07-04")
        self.assertEqual(status, 200)
        self.assertEqual(overview["overdue"], [])

    def test_review_summary_reports_progress_and_recommendations(self):
        self._insert_todo("已完成事项", "2026-07-02T12:00:00+08:00", done=True, done_at="2026-07-03T09:00:00+08:00")
        self._insert_todo("逾期事项", "2026-07-03T12:00:00+08:00", urgency=3)
        self._insert_todo("本周高优先级", "2026-07-05T12:00:00+08:00", urgency=2)

        status, data = self.request("GET", "/api/review/summary?days=7&today=2026-07-04")

        self.assertEqual(status, 200)
        self.assertEqual(data["rangeDays"], 7)
        self.assertEqual(data["metrics"]["completed"], 1)
        self.assertEqual(data["metrics"]["active"], 2)
        self.assertEqual(data["metrics"]["overdue"], 1)
        self.assertEqual(data["metrics"]["highPriority"], 2)
        self.assertTrue(data["recommendations"])
        self.assertIn("逾期", data["summary"])

    def _insert_todo(self, title, due_at, urgency=1, done=False, done_at=None):
        now = server._utc_now_iso()
        cur = self.conn.execute(
            """
            INSERT INTO todos(owner_user_id, client_id, title, note, urgency, repeat_rule, reminder_minutes, due_at, done, done_at, deleted_at, archived_at, created_at, updated_at)
            VALUES (1, ?, ?, '', ?, 'none', NULL, ?, ?, ?, NULL, NULL, ?, ?)
            """,
            (f"todo-{title}", title, urgency, due_at, 1 if done else 0, done_at, now, now),
        )
        return int(cur.lastrowid)


if __name__ == "__main__":
    unittest.main()

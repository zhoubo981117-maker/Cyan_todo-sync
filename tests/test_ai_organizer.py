import json
import os
import sqlite3
import time
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from io import StringIO
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ["TODO_DATA_DIR"] = str(Path(__file__).resolve().parent / "tmp_data")

import server  # noqa: E402


class AiOrganizerHelperTests(unittest.TestCase):
    def test_sanitize_ai_todo_items_clamps_and_cleans_values(self):
        raw = {
            "items": [
                {
                    "title": "  完成   方案评审  ",
                    "note": "  明确 风险点  ",
                    "urgency": 9,
                    "dueAt": "2026-05-06T18:30:00+08:00",
                    "subtasks": [" 准备材料 ", "", "同步结论"],
                }
            ]
        }

        items = server.sanitize_ai_todo_items(raw)

        self.assertEqual(items[0]["title"], "完成 方案评审")
        self.assertEqual(items[0]["note"], "明确 风险点")
        self.assertEqual(items[0]["urgency"], 3)
        self.assertEqual(items[0]["dueAt"], "2026-05-06T18:30:00+08:00")
        self.assertEqual(items[0]["subtasks"], ["准备材料", "同步结论"])

    def test_parse_ai_items_from_code_fence(self):
        text = """```json
{"items":[{"title":"买菜","urgency":1,"subtasks":["买鸡蛋"]}]}
```"""

        items = server.parse_ai_items_from_text(text)

        self.assertEqual(items[0]["title"], "买菜")
        self.assertEqual(items[0]["subtasks"], ["买鸡蛋"])

    def test_parse_ai_items_rejects_invalid_json(self):
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            server.parse_ai_items_from_text("not json")

    def test_sanitize_ai_todo_items_limits_items_and_subtasks(self):
        raw = {
            "items": [
                {"title": f"任务{i}", "subtasks": [f"子任务{j}" for j in range(20)]}
                for i in range(20)
            ]
        }

        items = server.sanitize_ai_todo_items(raw)

        self.assertEqual(len(items), 12)
        self.assertEqual(len(items[0]["subtasks"]), 12)

    def test_ai_prompt_contains_current_beijing_date(self):
        now = datetime(2026, 5, 5, 13, 40, tzinfo=timezone(timedelta(hours=8)))

        prompt = server._ai_prompt(now)

        self.assertIn("2026-05-05", prompt)
        self.assertIn("明天是 2026-05-06", prompt)
        self.assertIn("+08:00", prompt)

    def test_relative_due_fallback_repairs_stale_model_date(self):
        now = datetime(2026, 5, 5, 13, 40, tzinfo=timezone(timedelta(hours=8)))
        items = [{"title": "打篮球", "note": "", "urgency": 1, "dueAt": "2023-10-02T16:00:00+08:00", "subtasks": []}]

        fixed = server._apply_relative_due_fallback(items, "明天下午16点打篮球", now)

        self.assertEqual(fixed[0]["dueAt"], "2026-05-06T16:00:00+08:00")

    def test_parse_daily_plan_from_text(self):
        text = """```json
{"date":"2026-05-05","summary":"先做紧急事项","items":[{"time":"09:00","text":"完成方案评审","todoIds":[1,"2","bad"]}]}
```"""

        plan = server.parse_daily_plan_from_text(text)

        self.assertEqual(plan["date"], "2026-05-05")
        self.assertEqual(plan["items"][0]["todoIds"], [1, 2])


class AiOrganizerEndpointTests(unittest.TestCase):
    def setUp(self):
        self.old_db = server.DB
        self.old_ai_key = server.AI_API_KEY
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        server.init_db(self.conn)
        server.migrate_db(self.conn)
        salt = b"1" * 16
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
        server.AI_API_KEY = self.old_ai_key

    def request(self, body, token=True, path="/api/ai/organize", extra_headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {self.token}"
        headers.update(extra_headers or {})
        conn.request("POST", path, body=json.dumps(body), headers=headers)
        res = conn.getresponse()
        data = json.loads(res.read().decode("utf-8"))
        conn.close()
        return res.status, data

    def password_reset_request(self, email, extra_headers=None):
        return self.request(
            {"email": email},
            token=False,
            path="/api/password/forgot",
            extra_headers=extra_headers,
        )

    def password_reset_confirm(self, email, *, token="", code="", new_password="new-password"):
        return self.request(
            {"email": email, "token": token, "code": code, "newPassword": new_password},
            token=False,
            path="/api/password/forgot/confirm",
        )

    def get_request(self, path, token=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        auth_token = self.token if token is None else token
        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        conn.request("GET", path, headers=headers)
        res = conn.getresponse()
        data = json.loads(res.read().decode("utf-8"))
        conn.close()
        return res.status, data

    def test_ai_organize_requires_authentication(self):
        server.AI_API_KEY = "test"

        status, data = self.request({"text": "新增任务 买菜"}, token=False)

        self.assertEqual(status, 401)
        self.assertFalse(data["ok"])

    def test_ai_organize_rejects_empty_text(self):
        server.AI_API_KEY = "test"

        status, data = self.request({"text": "   "})

        self.assertEqual(status, 400)
        self.assertIn("text required", data["error"])

    def test_ai_organize_requires_ai_configuration(self):
        server.AI_API_KEY = ""

        status, data = self.request({"text": "新增任务 买菜"})

        self.assertEqual(status, 503)
        self.assertIn("AI not configured", data["error"])

    def test_ai_organize_returns_sanitized_drafts(self):
        server.AI_API_KEY = "test"
        content = json.dumps(
            {"items": [{"title": " 买菜 ", "urgency": 2, "subtasks": ["鸡蛋"]}]},
            ensure_ascii=False,
        )

        with patch.object(server, "call_xiaomi_chat_completion", return_value=content):
            status, data = self.request({"text": "明天记得买菜"})

        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["items"][0]["title"], "买菜")
        self.assertEqual(data["items"][0]["subtasks"], ["鸡蛋"])

    def test_ai_organize_handles_invalid_model_json(self):
        server.AI_API_KEY = "test"

        with patch.object(server, "call_xiaomi_chat_completion", return_value="bad"):
            status, data = self.request({"text": "明天记得买菜"})

        self.assertEqual(status, 502)
        self.assertIn("invalid JSON", data["error"])

    def test_daily_plan_returns_mocked_plan(self):
        server.AI_API_KEY = "test"
        self.conn.execute(
            """
            INSERT INTO todos(owner_user_id, client_id, title, note, urgency, repeat_rule, reminder_minutes, due_at, done, done_at, deleted_at, created_at, updated_at)
            VALUES (1, 'todo-1', '完成方案评审', '', 2, 'none', NULL, NULL, 0, NULL, NULL, ?, ?)
            """,
            (server._utc_now_iso(), server._utc_now_iso()),
        )
        plan = {"date": "2026-05-05", "summary": "先做评审", "items": [{"time": "09:00", "text": "完成方案评审", "todoIds": [1]}]}
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"}

        with patch.object(server, "call_xiaomi_daily_plan", return_value=plan):
            conn.request("POST", "/api/ai/daily-plan", body="{}", headers=headers)
            res = conn.getresponse()
            data = json.loads(res.read().decode("utf-8"))
        conn.close()

        self.assertEqual(res.status, 200)
        self.assertEqual(data["plan"]["summary"], "先做评审")
        self.assertEqual(data["todoCount"], 1)

    def test_short_feishu_url_verification_path(self):
        status, data = self.request(
            {"type": "url_verification", "challenge": "abc", "token": ""},
            token=False,
            path="/feishu",
        )

        self.assertEqual(status, 200)
        self.assertEqual(data["challenge"], "abc")

    def test_feishu_url_verification_ignores_token_mismatch(self):
        old_token = server.FEISHU_VERIFY_TOKEN
        server.FEISHU_VERIFY_TOKEN = "server-token"
        try:
            status, data = self.request(
                {"type": "url_verification", "challenge": "abc", "token": "console-token"},
                token=False,
                path="/api/feishu/events",
            )
        finally:
            server.FEISHU_VERIFY_TOKEN = old_token

        self.assertEqual(status, 200)
        self.assertEqual(data["challenge"], "abc")

    def test_password_reset_cooldown_is_not_externally_visible(self):
        env = {
            "TODO_PUBLIC_BASE_URL": "https://trusted.example/todo",
            "TODO_SMTP_HOST": "smtp.example",
            "TODO_SMTP_USER": "smtp-user",
            "TODO_SMTP_PASSWORD": "smtp-password",
            "TODO_SMTP_FROM": "noreply@example.com",
        }

        with patch.dict(os.environ, env, clear=False), patch.object(
            server, "_send_reset_email", return_value=True
        ):
            first_status, first_data = self.password_reset_request("me@example.com")
            second_status, second_data = self.password_reset_request("me@example.com")

        token_count = self.conn.execute("SELECT COUNT(*) FROM password_reset_tokens").fetchone()[0]
        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertEqual(first_data, second_data)
        self.assertEqual(token_count, 1)

    def test_password_reset_known_and_unknown_responses_match_when_email_is_sent(self):
        env = {
            "TODO_PUBLIC_BASE_URL": "https://trusted.example/todo",
            "TODO_SMTP_HOST": "smtp.example",
            "TODO_SMTP_USER": "smtp-user",
            "TODO_SMTP_PASSWORD": "smtp-password",
            "TODO_SMTP_FROM": "noreply@example.com",
        }

        with patch.dict(os.environ, env, clear=False), patch.object(
            server, "_send_reset_email", return_value=True
        ):
            known_status, known_data = self.password_reset_request("me@example.com")
            unknown_status, unknown_data = self.password_reset_request("unknown@example.com")

        self.assertEqual(known_status, 200)
        self.assertEqual(unknown_status, 200)
        self.assertEqual(known_data, unknown_data)

    def test_password_reset_known_and_unknown_responses_match_without_smtp(self):
        env = {
            "TODO_PUBLIC_BASE_URL": "",
            "TODO_SMTP_HOST": "",
            "TODO_SMTP_USER": "",
            "TODO_SMTP_PASSWORD": "",
            "TODO_SMTP_FROM": "",
        }

        with patch.dict(os.environ, env, clear=False), patch.object(
            server, "_send_reset_email", return_value=False
        ):
            known_status, known_data = self.password_reset_request("me@example.com")
            unknown_status, unknown_data = self.password_reset_request("unknown@example.com")

        self.assertEqual(known_status, 200)
        self.assertEqual(unknown_status, 200)
        self.assertEqual(known_data, unknown_data)

    def test_password_reset_logs_do_not_include_credentials_or_full_url(self):
        reset_token = "raw-reset-token-must-not-be-logged"
        reset_code = "424242"
        output = StringIO()
        env = {
            "TODO_PUBLIC_BASE_URL": "https://trusted.example/todo",
            "TODO_SMTP_HOST": "",
            "TODO_SMTP_USER": "",
            "TODO_SMTP_PASSWORD": "",
            "TODO_SMTP_FROM": "",
        }

        with (
            patch.dict(os.environ, env, clear=False),
            patch.object(server.secrets, "token_urlsafe", return_value=reset_token),
            patch.object(server.secrets, "randbelow", return_value=int(reset_code)),
            patch("sys.stdout", output),
        ):
            status, _ = self.password_reset_request("me@example.com")

        self.assertEqual(status, 200)
        logs = output.getvalue()
        self.assertIn("[password-reset] request received.", logs)
        self.assertIn("[password-reset] response.", logs)
        self.assertNotIn(reset_code, logs)
        self.assertNotIn(reset_token, logs)
        self.assertNotIn("resetToken=", logs)
        self.assertNotRegex(logs, r"url=https?://\S+")

    def test_password_reset_uses_public_base_url_and_ignores_request_headers(self):
        public_base_url = "https://trusted.example/todo"
        reset_token = "trusted-base-token"
        env = {
            "TODO_PUBLIC_BASE_URL": public_base_url,
            "TODO_SMTP_HOST": "smtp.example",
            "TODO_SMTP_USER": "smtp-user",
            "TODO_SMTP_PASSWORD": "smtp-password",
            "TODO_SMTP_FROM": "noreply@example.com",
        }

        with (
            patch.dict(os.environ, env, clear=False),
            patch.object(server.secrets, "token_urlsafe", return_value=reset_token),
            patch.object(server, "_send_reset_email", return_value=True) as send_email,
        ):
            status, _ = self.password_reset_request(
                "me@example.com",
                extra_headers={"Host": "attacker.invalid", "X-Forwarded-Proto": "http"},
            )

        self.assertEqual(status, 200)
        send_email.assert_called_once()
        reset_url = send_email.call_args.args[1]
        self.assertTrue(reset_url.startswith(public_base_url), reset_url)
        self.assertIn(f"resetToken={reset_token}", reset_url)
        self.assertNotIn("attacker.invalid", reset_url)
        self.assertTrue(reset_url.startswith("https://"), reset_url)

    def test_password_reset_without_public_base_url_omits_link(self):
        env = {
            "TODO_PUBLIC_BASE_URL": "",
            "TODO_SMTP_HOST": "smtp.example",
            "TODO_SMTP_USER": "smtp-user",
            "TODO_SMTP_PASSWORD": "smtp-password",
            "TODO_SMTP_FROM": "noreply@example.com",
        }

        with patch.dict(os.environ, env, clear=False), patch.object(
            server, "_send_reset_email", return_value=True
        ) as send_email:
            status, _ = self.password_reset_request(
                "me@example.com",
                extra_headers={"Host": "attacker.invalid", "X-Forwarded-Proto": "https"},
            )

        self.assertEqual(status, 200)
        send_email.assert_called_once()
        reset_url = send_email.call_args.args[1]
        self.assertFalse(reset_url, reset_url)

    def test_password_reset_code_is_not_stored_in_plaintext(self):
        reset_code = "424242"

        with patch.object(server.secrets, "randbelow", return_value=int(reset_code)), patch.object(
            server, "_send_reset_email", return_value=True
        ):
            status, _ = self.password_reset_request("me@example.com")

        row = self.conn.execute("SELECT * FROM password_reset_tokens").fetchone()
        stored_values = {str(value) for value in row}
        self.assertEqual(status, 200)
        self.assertNotIn(reset_code, stored_values)

    def test_password_reset_code_is_locked_after_five_failed_confirmations(self):
        reset_code = "424242"
        with patch.object(server.secrets, "randbelow", return_value=int(reset_code)), patch.object(
            server, "_send_reset_email", return_value=True
        ):
            status, _ = self.password_reset_request("me@example.com")
        self.assertEqual(status, 200)

        for _ in range(5):
            failed_status, _ = self.password_reset_confirm("me@example.com", code="000000")
            self.assertEqual(failed_status, 400)

        locked_status, _ = self.password_reset_confirm("me@example.com", code=reset_code)
        self.assertEqual(locked_status, 400)

    def test_password_reset_success_invalidates_all_unused_credentials(self):
        tokens = ["reset-token-a", "reset-token-b"]
        codes = [111111, 222222]
        with patch.object(server.secrets, "token_urlsafe", side_effect=tokens), patch.object(
            server.secrets, "randbelow", side_effect=codes
        ), patch.object(server, "_send_reset_email", return_value=True):
            first_status, _ = self.password_reset_request("me@example.com")
            old_created_at = (
                datetime.now(timezone.utc)
                - timedelta(seconds=server.RESET_REQUEST_COOLDOWN_SECONDS + 5)
            ).replace(microsecond=0).isoformat()
            self.conn.execute(
                "UPDATE password_reset_tokens SET created_at = ?",
                (old_created_at,),
            )
            second_status, _ = self.password_reset_request("me@example.com")

        confirm_status, _ = self.password_reset_confirm("me@example.com", token=tokens[1])
        replay_status, _ = self.password_reset_confirm("me@example.com", token=tokens[0])
        unused_count = self.conn.execute(
            "SELECT COUNT(*) FROM password_reset_tokens WHERE used_at IS NULL"
        ).fetchone()[0]

        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertEqual(confirm_status, 200)
        self.assertEqual(replay_status, 400)
        self.assertEqual(unused_count, 0)

    def test_password_reset_revokes_legacy_jwt_after_success(self):
        before_status, _ = self.get_request("/api/me")
        reset_token = "reset-token-for-session-revoke"
        with patch.object(server.secrets, "token_urlsafe", return_value=reset_token), patch.object(
            server, "_send_reset_email", return_value=True
        ):
            forgot_status, _ = self.password_reset_request("me@example.com")
        confirm_status, _ = self.password_reset_confirm("me@example.com", token=reset_token)
        after_status, _ = self.get_request("/api/me")

        # 兼容升级前签发且不含 ver 的 JWT：session_version=0 时仍有效；
        # 密码重置成功递增版本后，同一旧 JWT 必须立即失效。
        self.assertEqual(before_status, 200)
        self.assertEqual(forgot_status, 200)
        self.assertEqual(confirm_status, 200)
        self.assertEqual(after_status, 401)

    def test_password_reset_credential_creation_locks_cooldown_and_insert_atomically(self):
        class FakeResult:
            def fetchone(self):
                return None

        class FakePgConnection:
            def __init__(self):
                self.events = []
                self.in_atomic = False

            @contextmanager
            def atomic(self):
                self.events.append(("atomic-enter",))
                self.in_atomic = True
                try:
                    yield self
                finally:
                    self.in_atomic = False
                    self.events.append(("atomic-exit",))

            def advisory_xact_lock(self, *scope):
                self.assert_in_atomic()
                self.events.append(("lock", *scope))

            def execute(self, query, params=()):
                self.assert_in_atomic()
                operation = "insert" if "INSERT INTO password_reset_tokens" in query else "select"
                self.events.append((operation, tuple(params)))
                return FakeResult()

            def assert_in_atomic(self):
                if not self.in_atomic:
                    raise AssertionError("cooldown check and insert must run inside atomic()")

        conn = FakePgConnection()
        created = server._create_password_reset_credential(
            conn,
            user_id=73,
            now=datetime(2026, 7, 14, 9, 0, tzinfo=timezone.utc),
            token="concurrent-token",
            code="424242",
        )

        self.assertTrue(created)
        self.assertEqual(conn.events[0], ("atomic-enter",))
        self.assertEqual(conn.events[1], ("lock", "password-reset", 73))
        self.assertEqual([event[0] for event in conn.events].count("select"), 1)
        self.assertEqual([event[0] for event in conn.events].count("insert"), 1)
        self.assertEqual(conn.events[-1], ("atomic-exit",))


if __name__ == "__main__":
    unittest.main()

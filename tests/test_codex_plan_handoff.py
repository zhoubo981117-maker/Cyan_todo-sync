import copy
import io
import json
import os
import sqlite3
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch


os.environ["TODO_DATA_DIR"] = str(Path(__file__).resolve().parent / "tmp_data")

import server  # noqa: E402


class _PingRequiredConnection:
    def __init__(self, delegate):
        self.delegate = delegate
        self.ready = False
        self.ping_calls = 0

    def ping(self):
        self.ping_calls += 1
        self.ready = True

    def execute(self, sql, params=()):
        if not self.ready:
            raise RuntimeError("database ping required before business SQL")
        return self.delegate.execute(sql, params)


class CodexPlanHandoffTests(unittest.TestCase):
    def setUp(self):
        self.old_db = server.DB
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        server.init_db(self.conn)
        server.migrate_db(self.conn)

        now = server._utc_now_iso()
        for email, marker in (("me@example.com", b"7"), ("other@example.com", b"8")):
            salt = marker * 16
            self.conn.execute(
                "INSERT INTO users(email, pw_salt, pw_hash, created_at) VALUES (?, ?, ?, ?)",
                (email, salt, server.password_hash("password", salt), now),
            )
        self.user_id = int(
            self.conn.execute("SELECT id FROM users WHERE email = 'me@example.com'").fetchone()["id"]
        )
        self.other_user_id = int(
            self.conn.execute("SELECT id FROM users WHERE email = 'other@example.com'").fetchone()["id"]
        )
        self.token = self._token_for(self.user_id, "me@example.com")
        self.other_token = self._token_for(self.other_user_id, "other@example.com")

        server.DB = self.conn
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()
        self.conn.close()
        server.DB = self.old_db

    @staticmethod
    def _token_for(user_id, email):
        return server.sign_token(
            {"uid": user_id, "email": email, "exp": int(time.time()) + 3600}
        )

    def request(self, method, path, body=None, token=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=8)
        headers = {"Content-Type": "application/json"}
        effective_token = self.token if token is None else token
        if effective_token is not False:
            headers["Authorization"] = f"Bearer {effective_token}"
        payload = (
            None
            if body is None
            else json.dumps(body, ensure_ascii=False).encode("utf-8")
        )
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        data = json.loads(raw) if raw else {}
        conn.close()
        return response.status, data

    @staticmethod
    def item(
        source_key,
        title=None,
        minutes=30,
        note="",
        urgency=1,
        start=None,
        due_at=None,
    ):
        return {
            "sourceKey": source_key,
            "title": title or source_key,
            "note": note,
            "urgency": urgency,
            "plannedStart": start,
            "plannedMinutes": minutes,
            "dueAt": due_at,
        }

    @classmethod
    def payload(
        cls,
        plan_date="2026-07-13",
        revision="v1",
        base_revision=None,
        items=None,
        capacity=120,
        source="codex",
    ):
        return {
            "source": source,
            "planDate": plan_date,
            "revision": revision,
            "baseRevision": base_revision,
            "capacityMinutes": capacity,
            "items": items or [cls.item("task-1")],
        }

    def apply_ok(self, payload, token=None):
        status, data = self.request(
            "POST", "/api/planning/codex/apply", payload, token=token
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"), data)
        self.assertTrue(data.get("applied"), data)
        return data

    def preview_ok(self, payload, token=None):
        status, data = self.request(
            "POST", "/api/planning/codex/preview", payload, token=token
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"), data)
        return data

    def table_count(self, table, where="", params=()):
        try:
            row = self.conn.execute(
                f"SELECT COUNT(*) AS count FROM {table} {where}", params
            ).fetchone()
        except sqlite3.OperationalError:
            return 0
        return int(row["count"])

    def plan_item_rows(self, plan_date, user_id=None):
        user_id = self.user_id if user_id is None else user_id
        return self.conn.execute(
            """
            SELECT dpi.*, dp.revision, dp.source, dp.plan_date,
                   t.id AS linked_todo_id, t.client_id, t.title AS todo_title,
                   t.note AS todo_note, t.urgency AS todo_urgency,
                   t.due_at AS todo_due_at, t.done, t.done_at,
                   t.deleted_at, t.archived_at, t.updated_at AS todo_updated_at
            FROM daily_plans dp
            JOIN daily_plan_items dpi ON dpi.daily_plan_id = dp.id
            LEFT JOIN todos t ON t.id = dpi.todo_id
            WHERE dp.owner_user_id = ? AND dp.source = 'codex' AND dp.plan_date = ?
            ORDER BY dpi.source_key
            """,
            (user_id, plan_date),
        ).fetchall()

    def row_by_key(self, plan_date, source_key, user_id=None):
        rows = self.plan_item_rows(plan_date, user_id=user_id)
        return next(row for row in rows if row["source_key"] == source_key)

    def assert_invalid_plan(self, payload):
        before = (
            self.table_count("todos"),
            self.table_count("daily_plans"),
            self.table_count("daily_plan_items"),
        )
        status, data = self.request("POST", "/api/planning/codex/preview", payload)
        self.assertEqual(status, 400, data)
        self.assertFalse(data.get("ok", True), data)
        self.assertEqual(data.get("code"), "INVALID_PLAN", data)
        self.assertEqual(
            before,
            (
                self.table_count("todos"),
                self.table_count("daily_plans"),
                self.table_count("daily_plan_items"),
            ),
        )

    def test_schema_constraints_and_reinitialization_preserve_existing_data(self):
        tables = {
            row["name"]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        self.assertTrue({"daily_plans", "daily_plan_items"}.issubset(tables), tables)

        plan_columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(daily_plans)")
        }
        item_columns = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(daily_plan_items)")
        }
        self.assertTrue(
            {
                "id",
                "owner_user_id",
                "source",
                "plan_date",
                "revision",
                "content_hash",
                "capacity_minutes",
                "payload_json",
                "created_at",
                "updated_at",
            }.issubset(plan_columns)
        )
        self.assertTrue(
            {
                "id",
                "daily_plan_id",
                "source_key",
                "todo_id",
                "title",
                "note",
                "urgency",
                "due_at",
                "planned_start",
                "planned_minutes",
                "state",
                "created_at",
                "updated_at",
            }.issubset(item_columns)
        )
        todo_columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(todos)")
        }
        self.assertTrue(
            {"plan_date", "planned_start", "planned_minutes"}.isdisjoint(todo_columns)
        )

        unique_sets = {}
        for table in ("daily_plans", "daily_plan_items"):
            unique_sets[table] = {
                tuple(
                    row["name"]
                    for row in self.conn.execute(
                        f"PRAGMA index_info({index['name']})"
                    ).fetchall()
                )
                for index in self.conn.execute(
                    f"PRAGMA index_list({table})"
                ).fetchall()
                if int(index["unique"])
            }
        self.assertIn(
            ("owner_user_id", "source", "plan_date"), unique_sets["daily_plans"]
        )
        self.assertIn(
            ("daily_plan_id", "source_key"), unique_sets["daily_plan_items"]
        )

        now = server._utc_now_iso()
        todo = self.conn.execute(
            """
            INSERT INTO todos(
              owner_user_id, client_id, title, note, urgency, repeat_rule,
              reminder_minutes, due_at, done, done_at, deleted_at, archived_at,
              created_at, updated_at
            ) VALUES (?, 'legacy-todo', '既有任务', '保留', 2, 'none',
                      NULL, NULL, 0, NULL, NULL, NULL, ?, ?)
            """,
            (self.user_id, now, now),
        )
        todo_id = int(todo.lastrowid)
        server.init_db(self.conn)
        server.migrate_db(self.conn)
        legacy = self.conn.execute(
            "SELECT title, note, urgency FROM todos WHERE id = ?", (todo_id,)
        ).fetchone()
        self.assertEqual(dict(legacy), {"title": "既有任务", "note": "保留", "urgency": 2})

        plan_id = int(
            self.conn.execute(
                """
                INSERT INTO daily_plans(
                  owner_user_id, source, plan_date, revision, content_hash,
                  capacity_minutes, payload_json, created_at, updated_at
                ) VALUES (?, 'codex', '2026-07-13', 'v1', ?, 120, '{}', ?, ?)
                """,
                (self.user_id, "a" * 64, now, now),
            ).lastrowid
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO daily_plans(
                  owner_user_id, source, plan_date, revision, content_hash,
                  capacity_minutes, payload_json, created_at, updated_at
                ) VALUES (?, 'codex', '2026-07-13', 'v2', ?, 120, '{}', ?, ?)
                """,
                (self.user_id, "b" * 64, now, now),
            )
        other_plan_id = int(
            self.conn.execute(
                """
                INSERT INTO daily_plans(
                  owner_user_id, source, plan_date, revision, content_hash,
                  capacity_minutes, payload_json, created_at, updated_at
                ) VALUES (?, 'codex', '2026-07-13', 'v1', ?, 120, '{}', ?, ?)
                """,
                (self.other_user_id, "a" * 64, now, now),
            ).lastrowid
        )
        self.conn.execute(
            """
            INSERT INTO daily_plan_items(
              daily_plan_id, source_key, todo_id, title, note, urgency, due_at,
              planned_start, planned_minutes, state, created_at, updated_at
            ) VALUES (?, 'same-key', ?, '任务', '', 1, NULL, NULL, 30, 'active', ?, ?)
            """,
            (plan_id, todo_id, now, now),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO daily_plan_items(
                  daily_plan_id, source_key, todo_id, title, note, urgency, due_at,
                  planned_start, planned_minutes, state, created_at, updated_at
                ) VALUES (?, 'same-key', NULL, '重复', '', 1, NULL, NULL, 30, 'active', ?, ?)
                """,
                (plan_id, now, now),
            )
        self.conn.execute(
            """
            INSERT INTO daily_plan_items(
              daily_plan_id, source_key, todo_id, title, note, urgency, due_at,
              planned_start, planned_minutes, state, created_at, updated_at
            ) VALUES (?, 'same-key', NULL, '另一账号', '', 1, NULL, NULL, 30, 'active', ?, ?)
            """,
            (other_plan_id, now, now),
        )
        self.conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
        self.assertIsNone(
            self.conn.execute(
                "SELECT todo_id FROM daily_plan_items WHERE daily_plan_id = ?",
                (plan_id,),
            ).fetchone()["todo_id"]
        )
        self.conn.execute("DELETE FROM daily_plans WHERE id = ?", (plan_id,))
        self.assertEqual(
            self.table_count("daily_plan_items", "WHERE daily_plan_id = ?", (plan_id,)),
            0,
        )

    def test_all_plan_endpoints_require_authentication(self):
        payload = self.payload()
        for method, path, body in (
            ("POST", "/api/planning/codex/preview", payload),
            ("POST", "/api/planning/codex/apply", payload),
            ("GET", "/api/planning/codex?date=2026-07-13&source=codex", None),
        ):
            with self.subTest(method=method, path=path):
                status, data = self.request(method, path, body, token=False)
                self.assertEqual(status, 401, data)
                self.assertNotIn(self.token, json.dumps(data))

    def test_preview_normalizes_defaults_and_content_hash(self):
        minimal = {
            "source": " codex ",
            "planDate": "2026-07-13",
            "revision": " v1 ",
            "baseRevision": None,
            "items": [
                {
                    "sourceKey": " route-map ",
                    "title": " 建立统一路线图 ",
                    "plannedMinutes": 5,
                }
            ],
        }
        first = self.preview_ok(minimal)
        self.assertEqual(first["plan"]["source"], "codex")
        self.assertEqual(first["plan"]["revision"], "v1")
        self.assertEqual(first["plan"]["capacityMinutes"], 120)
        self.assertEqual(first["plan"]["plannedMinutes"], 5)
        self.assertEqual(first["plan"]["remainingMinutes"], 115)
        self.assertRegex(first["plan"]["contentHash"], r"^[0-9a-f]{64}$")
        self.assertEqual(first["actions"][0]["sourceKey"], "route-map")
        self.assertEqual(first["actions"][0]["title"], "建立统一路线图")

        explicit = self.payload(
            revision="v1",
            items=[self.item("route-map", "建立统一路线图", minutes=5)],
        )
        second = self.preview_ok(explicit)
        self.assertEqual(first["plan"]["contentHash"], second["plan"]["contentHash"])
        self.assertEqual(self.table_count("daily_plans"), 0)
        self.assertEqual(self.table_count("todos"), 0)

    def test_preview_rejects_invalid_top_level_fields_without_writes(self):
        base = self.payload()
        cases = []
        for field in ("source", "planDate", "revision", "baseRevision", "items"):
            value = copy.deepcopy(base)
            del value[field]
            cases.append((f"missing-{field}", value))
        for name, field, bad in (
            ("empty-source", "source", " "),
            ("long-source", "source", "s" * 33),
            ("bad-date-width", "planDate", "2026-7-13"),
            ("bad-date-value", "planDate", "2026-02-30"),
            ("empty-revision", "revision", ""),
            ("long-revision", "revision", "r" * 65),
            ("low-capacity", "capacityMinutes", 29),
            ("high-capacity", "capacityMinutes", 721),
            ("empty-items", "items", []),
            ("not-array-items", "items", {}),
            (
                "too-many-items",
                "items",
                [self.item(f"key-{index}", minutes=5) for index in range(21)],
            ),
        ):
            value = copy.deepcopy(base)
            value[field] = bad
            cases.append((name, value))
        for name, value in cases:
            with self.subTest(case=name):
                self.assert_invalid_plan(value)

    def test_preview_rejects_invalid_item_fields_and_duplicate_keys(self):
        base = self.payload()
        cases = []
        for field in ("sourceKey", "title", "plannedMinutes"):
            value = copy.deepcopy(base)
            del value["items"][0][field]
            cases.append((f"missing-{field}", value))
        for name, field, bad in (
            ("empty-key", "sourceKey", " "),
            ("long-key", "sourceKey", "k" * 81),
            ("empty-title", "title", " "),
            ("long-title", "title", "t" * 161),
            ("long-note", "note", "n" * 1001),
            ("low-urgency", "urgency", -1),
            ("high-urgency", "urgency", 4),
            ("unknown-urgency", "urgency", "urgent"),
            ("short-time", "plannedStart", "9:00"),
            ("bad-hour", "plannedStart", "24:00"),
            ("bad-minute", "plannedStart", "09:60"),
            ("low-minutes", "plannedMinutes", 4),
            ("high-minutes", "plannedMinutes", 481),
            ("negative-minutes", "plannedMinutes", -30),
            ("naive-due", "dueAt", "2026-07-13T20:00:00"),
            ("bad-due", "dueAt", "tomorrow"),
        ):
            value = copy.deepcopy(base)
            value["items"][0][field] = bad
            cases.append((name, value))
        duplicate = copy.deepcopy(base)
        duplicate["items"].append(self.item("task-1", "重复 key"))
        cases.append(("duplicate-key", duplicate))
        for name, value in cases:
            with self.subTest(case=name):
                self.assert_invalid_plan(value)

    def test_preview_is_side_effect_free_and_reports_110_of_120(self):
        payload = self.payload(
            items=[
                self.item("route-map", "路线图", 30, start="19:00"),
                self.item("project-spec", "规格", 60, start="19:30"),
                self.item("english", "英语", 20, start="20:30"),
            ]
        )
        before = (self.table_count("todos"), self.table_count("daily_plans"))
        data = self.preview_ok(payload)
        self.assertEqual(data["plan"]["plannedMinutes"], 110)
        self.assertEqual(data["plan"]["remainingMinutes"], 10)
        self.assertFalse(data["plan"]["overCapacity"])
        self.assertTrue(data["canApply"])
        self.assertFalse(data["alreadyApplied"])
        self.assertEqual([action["action"] for action in data["actions"]], ["create"] * 3)
        self.assertEqual(
            data["counts"],
            {
                "create": 3,
                "update": 0,
                "keep": 0,
                "carryover": 0,
                "remove": 0,
                "protected": 0,
                "conflict": 0,
            },
        )
        self.assertEqual(before, (self.table_count("todos"), self.table_count("daily_plans")))
        self.assertEqual(self.table_count("daily_plan_items"), 0)

    def test_over_capacity_blocks_apply_until_capacity_is_explicitly_adjusted(self):
        payload = self.payload(
            items=[self.item("one", minutes=60), self.item("two", minutes=65)]
        )
        preview = self.preview_ok(payload)
        self.assertEqual(preview["plan"]["plannedMinutes"], 125)
        self.assertEqual(preview["plan"]["remainingMinutes"], -5)
        self.assertTrue(preview["plan"]["overCapacity"])
        self.assertFalse(preview["canApply"])
        status, data = self.request("POST", "/api/planning/codex/apply", payload)
        self.assertEqual(status, 409, data)
        self.assertEqual(data.get("code"), "PLAN_NOT_APPLICABLE")
        self.assertEqual(self.table_count("daily_plans"), 0)
        self.assertEqual(self.table_count("todos"), 0)

        payload["capacityMinutes"] = 125
        adjusted = self.preview_ok(payload)
        self.assertTrue(adjusted["canApply"])
        applied = self.apply_ok(payload)
        self.assertEqual(applied["counts"]["created"], 2)

    def test_preview_apply_and_get_are_scoped_to_authenticated_account(self):
        payload = self.payload(items=[self.item("shared-key", "账号内任务")])
        self.apply_ok(payload, token=self.other_token)

        status, mine = self.request(
            "GET", "/api/planning/codex?date=2026-07-13&source=codex"
        )
        self.assertEqual(status, 200, mine)
        self.assertIsNone(mine["plan"])
        preview = self.preview_ok(payload)
        self.assertEqual(preview["actions"][0]["action"], "create")
        self.apply_ok(payload)

        self.assertEqual(
            self.table_count(
                "daily_plans", "WHERE source = 'codex' AND plan_date = '2026-07-13'"
            ),
            2,
        )
        mine_row = self.row_by_key("2026-07-13", "shared-key")
        other_row = self.row_by_key(
            "2026-07-13", "shared-key", user_id=self.other_user_id
        )
        self.assertNotEqual(mine_row["linked_todo_id"], other_row["linked_todo_id"])
        self.assertNotEqual(mine_row["client_id"], other_row["client_id"])

    def test_preview_reports_create_update_keep_remove_and_protected_actions(self):
        v1_items = [
            self.item("update", "旧标题"),
            self.item("keep", "保持"),
            self.item("remove", "移出"),
            self.item("protect", "计划标题"),
        ]
        self.apply_ok(self.payload(items=v1_items))
        protected = self.row_by_key("2026-07-13", "protect")
        status, data = self.request(
            "PATCH",
            f"/api/todos/{protected['linked_todo_id']}",
            {"title": "用户手工标题"},
        )
        self.assertEqual(status, 200, data)

        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[
                self.item("update", "新标题"),
                self.item("keep", "保持"),
                self.item("protect", "Codex 新标题"),
                self.item("create", "新增"),
            ],
        )
        preview = self.preview_ok(v2)
        actions = {action["sourceKey"]: action for action in preview["actions"]}
        self.assertEqual(
            {key: value["action"] for key, value in actions.items()},
            {
                "update": "update",
                "keep": "keep",
                "protect": "protected",
                "create": "create",
                "remove": "remove",
            },
        )
        self.assertEqual(actions["protect"]["protectedFields"], ["title"])
        self.assertEqual(
            preview["counts"],
            {
                "create": 1,
                "update": 1,
                "keep": 1,
                "carryover": 0,
                "remove": 1,
                "protected": 1,
                "conflict": 0,
            },
        )

    def test_apply_is_idempotent_across_three_identical_submissions(self):
        payload = self.payload(
            items=[
                self.item("route-map", "路线图", 30),
                self.item("spec", "规格", 60),
                self.item("english", "英语", 20),
            ]
        )
        first = self.apply_ok(payload)
        first_rows = self.plan_item_rows("2026-07-13")
        first_links = {
            row["source_key"]: (row["linked_todo_id"], row["client_id"])
            for row in first_rows
        }
        second = self.apply_ok(payload)
        third = self.apply_ok(payload)

        self.assertFalse(first["idempotent"])
        self.assertEqual(first["counts"]["created"], 3)
        for repeated in (second, third):
            self.assertTrue(repeated["idempotent"])
            self.assertEqual(repeated["counts"]["created"], 0)
            self.assertEqual(repeated["counts"]["kept"], 3)
        self.assertEqual(self.table_count("daily_plans"), 1)
        self.assertEqual(self.table_count("daily_plan_items"), 3)
        self.assertEqual(self.table_count("todos"), 3)
        self.assertEqual(
            first_links,
            {
                row["source_key"]: (row["linked_todo_id"], row["client_id"])
                for row in self.plan_item_rows("2026-07-13")
            },
        )

        status, current = self.request(
            "GET", "/api/planning/codex?date=2026-07-13&source=codex"
        )
        self.assertEqual(status, 200, current)
        self.assertEqual(current["plan"]["revision"], "v1")
        self.assertEqual(len(current["plan"]["items"]), 3)
        self.assertTrue(all(item["todo"]["id"] for item in current["plan"]["items"]))

    def test_revision_conflict_and_stale_base_never_roll_back_current_plan(self):
        v1 = self.payload(items=[self.item("stable", "版本一")])
        self.apply_ok(v1)
        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[self.item("stable", "版本二")],
        )
        self.apply_ok(v2)

        retry = self.apply_ok(v2)
        self.assertTrue(retry["idempotent"])
        conflict = copy.deepcopy(v2)
        conflict["items"][0]["title"] = "同修订不同内容"
        status, data = self.request(
            "POST", "/api/planning/codex/apply", conflict
        )
        self.assertEqual(status, 409, data)
        self.assertEqual(data.get("code"), "REVISION_CONFLICT")

        stale = self.payload(
            revision="v3",
            base_revision="v1",
            items=[self.item("stable", "迟到版本三")],
        )
        status, data = self.request("POST", "/api/planning/codex/apply", stale)
        self.assertEqual(status, 409, data)
        self.assertEqual(data.get("code"), "STALE_PLAN")
        self.assertEqual(data.get("currentRevision"), "v2")

        status, replay = self.request("POST", "/api/planning/codex/apply", v1)
        self.assertEqual(status, 409, replay)
        self.assertEqual(replay.get("code"), "STALE_PLAN")
        self.assertEqual(replay.get("currentRevision"), "v2")
        row = self.row_by_key("2026-07-13", "stable")
        self.assertEqual(row["revision"], "v2")
        self.assertEqual(row["todo_title"], "版本二")
        self.assertEqual(self.table_count("todos"), 1)

    def test_apply_protects_each_manual_field_and_updates_unmodified_fields(self):
        old_due = "2026-07-20T20:00:00+08:00"
        new_due = "2026-07-21T20:00:00+08:00"
        v1 = self.payload(
            items=[
                self.item(
                    "all-manual",
                    "旧标题",
                    note="旧备注",
                    urgency=1,
                    due_at=old_due,
                ),
                self.item(
                    "title-only",
                    "旧标题二",
                    note="旧备注二",
                    urgency=1,
                    due_at=old_due,
                ),
            ]
        )
        self.apply_ok(v1)
        all_row = self.row_by_key("2026-07-13", "all-manual")
        partial_row = self.row_by_key("2026-07-13", "title-only")
        self.conn.execute(
            """
            UPDATE todos
            SET title = '用户标题', note = '用户备注', urgency = 3,
                due_at = '2026-08-01T09:00:00+08:00', updated_at = ?
            WHERE id = ?
            """,
            (server._utc_now_iso(), all_row["linked_todo_id"]),
        )
        self.conn.execute(
            "UPDATE todos SET title = '只保护标题', updated_at = ? WHERE id = ?",
            (server._utc_now_iso(), partial_row["linked_todo_id"]),
        )

        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[
                self.item(
                    "all-manual",
                    "Codex 标题",
                    minutes=45,
                    note="Codex 备注",
                    urgency=2,
                    start="19:00",
                    due_at=new_due,
                ),
                self.item(
                    "title-only",
                    "Codex 标题二",
                    minutes=40,
                    note="Codex 备注二",
                    urgency=2,
                    start="20:00",
                    due_at=new_due,
                ),
            ],
        )
        preview = self.preview_ok(v2)
        actions = {action["sourceKey"]: action for action in preview["actions"]}
        self.assertEqual(
            set(actions["all-manual"]["protectedFields"]),
            {"title", "note", "urgency", "dueAt"},
        )
        self.assertEqual(actions["title-only"]["protectedFields"], ["title"])
        applied = self.apply_ok(v2)
        self.assertEqual(applied["counts"]["protected"], 2)

        all_after = self.row_by_key("2026-07-13", "all-manual")
        self.assertEqual(all_after["todo_title"], "用户标题")
        self.assertEqual(all_after["todo_note"], "用户备注")
        self.assertEqual(all_after["todo_urgency"], 3)
        self.assertEqual(all_after["todo_due_at"], "2026-08-01T09:00:00+08:00")
        self.assertEqual(all_after["planned_start"], "19:00")
        self.assertEqual(all_after["planned_minutes"], 45)
        self.assertEqual(all_after["title"], "Codex 标题")
        self.assertEqual(all_after["note"], "Codex 备注")

        partial_after = self.row_by_key("2026-07-13", "title-only")
        self.assertEqual(partial_after["todo_title"], "只保护标题")
        self.assertEqual(partial_after["todo_note"], "Codex 备注二")
        self.assertEqual(partial_after["todo_urgency"], 2)
        self.assertEqual(partial_after["todo_due_at"], new_due)

    def test_planned_time_and_minutes_never_become_todo_due_date(self):
        due_at = "2026-07-31T18:00:00+08:00"
        v1 = self.payload(
            items=[
                self.item("schedule-only", "执行安排", 30, start="19:00"),
                self.item(
                    "real-deadline",
                    "真实截止",
                    20,
                    start="20:00",
                    due_at=due_at,
                ),
            ]
        )
        self.apply_ok(v1)
        schedule = self.row_by_key("2026-07-13", "schedule-only")
        deadline = self.row_by_key("2026-07-13", "real-deadline")
        self.assertIsNone(schedule["todo_due_at"])
        self.assertEqual(schedule["planned_start"], "19:00")
        self.assertEqual(schedule["planned_minutes"], 30)
        self.assertEqual(deadline["todo_due_at"], due_at)

        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[
                self.item("schedule-only", "执行安排", 45, start="21:00"),
                self.item(
                    "real-deadline",
                    "真实截止",
                    20,
                    start="20:30",
                    due_at=due_at,
                ),
            ],
        )
        self.apply_ok(v2)
        schedule = self.row_by_key("2026-07-13", "schedule-only")
        self.assertIsNone(schedule["todo_due_at"])
        self.assertEqual(schedule["planned_start"], "21:00")
        self.assertEqual(schedule["planned_minutes"], 45)

    def test_done_deleted_and_archived_todos_block_reopen_and_replacement(self):
        v1 = self.payload(
            items=[
                self.item("done", "完成态"),
                self.item("deleted", "删除态"),
                self.item("archived", "归档态"),
            ]
        )
        self.apply_ok(v1)
        now = "2026-07-13T12:00:00+00:00"
        rows = {row["source_key"]: row for row in self.plan_item_rows("2026-07-13")}
        self.conn.execute(
            "UPDATE todos SET done = 1, done_at = ?, updated_at = ? WHERE id = ?",
            (now, now, rows["done"]["linked_todo_id"]),
        )
        self.conn.execute(
            "UPDATE todos SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (now, now, rows["deleted"]["linked_todo_id"]),
        )
        self.conn.execute(
            "UPDATE todos SET archived_at = ?, updated_at = ? WHERE id = ?",
            (now, now, rows["archived"]["linked_todo_id"]),
        )

        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[
                self.item("done", "不能重开完成态"),
                self.item("deleted", "不能恢复删除态"),
                self.item("archived", "不能恢复归档态"),
            ],
        )
        preview = self.preview_ok(v2)
        self.assertFalse(preview["canApply"])
        self.assertEqual(preview["counts"]["conflict"], 3)
        self.assertEqual(
            {action["sourceKey"]: action["action"] for action in preview["actions"]},
            {"done": "conflict", "deleted": "conflict", "archived": "conflict"},
        )
        status, data = self.request("POST", "/api/planning/codex/apply", v2)
        self.assertEqual(status, 409, data)
        self.assertEqual(data.get("code"), "PLAN_NOT_APPLICABLE")
        self.assertEqual(self.table_count("todos"), 3)
        plan = self.conn.execute(
            "SELECT revision FROM daily_plans WHERE owner_user_id = ?",
            (self.user_id,),
        ).fetchone()
        self.assertEqual(plan["revision"], "v1")

    def test_removing_item_marks_it_removed_without_deleting_todo(self):
        self.apply_ok(
            self.payload(
                items=[self.item("stay", "保留"), self.item("leave", "移出")]
            )
        )
        original = self.row_by_key("2026-07-13", "leave")
        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[self.item("stay", "保留")],
        )
        applied = self.apply_ok(v2)
        self.assertEqual(applied["counts"]["removed"], 1)
        removed = self.row_by_key("2026-07-13", "leave")
        self.assertEqual(removed["state"], "removed")
        self.assertEqual(removed["linked_todo_id"], original["linked_todo_id"])
        self.assertIsNone(removed["deleted_at"])
        self.assertEqual(self.table_count("todos"), 2)

        status, current = self.request(
            "GET", "/api/planning/codex?date=2026-07-13&source=codex"
        )
        self.assertEqual(status, 200, current)
        states = {item["sourceKey"]: item["state"] for item in current["plan"]["items"]}
        self.assertEqual(states, {"stay": "active", "leave": "removed"})

    def test_apply_rolls_back_every_write_when_todo_insert_fails_midflight(self):
        now = server._utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO todos(
              owner_user_id, client_id, title, note, urgency, repeat_rule,
              reminder_minutes, due_at, done, done_at, deleted_at, archived_at,
              created_at, updated_at
            ) VALUES (?, 'baseline', '既有任务', '', 1, 'none', NULL, NULL,
                      0, NULL, NULL, NULL, ?, ?)
            """,
            (self.user_id, now, now),
        )
        self.conn.execute(
            """
            CREATE TRIGGER fail_codex_todo
            BEFORE INSERT ON todos
            WHEN NEW.title = 'ROLLBACK_SENTINEL'
            BEGIN
              SELECT RAISE(ABORT, 'injected plan failure');
            END
            """
        )
        payload = self.payload(
            items=[
                self.item("first", "事务中的第一项"),
                self.item("boom", "ROLLBACK_SENTINEL"),
            ]
        )
        status, data = self.request("POST", "/api/planning/codex/apply", payload)
        self.assertIn(status, (409, 500), data)
        self.assertFalse(data.get("ok", True), data)
        self.assertEqual(self.table_count("daily_plans"), 0)
        self.assertEqual(self.table_count("daily_plan_items"), 0)
        self.assertEqual(self.table_count("todos"), 1)
        baseline = self.conn.execute(
            "SELECT title, deleted_at FROM todos WHERE client_id = 'baseline'"
        ).fetchone()
        self.assertEqual(baseline["title"], "既有任务")
        self.assertIsNone(baseline["deleted_at"])

    def test_unhandled_preview_error_logs_safe_diagnostics_without_secrets(self):
        exception_message = (
            "EXCEPTION_MESSAGE_MUST_NOT_LEAK "
            "private.person@example.test Password-Must-Not-Leak body-token-must-not-leak"
        )
        payload = self.payload()
        payload.update(
            {
                "email": "private.person@example.test",
                "password": "Password-Must-Not-Leak",
                "token": "body-token-must-not-leak",
                "requestBodyMarker": "REQUEST_BODY_MUST_NOT_LEAK",
            }
        )

        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            with patch.object(
                server,
                "preview_codex_plan",
                side_effect=RuntimeError(exception_message),
            ):
                status, data = self.request(
                    "POST", "/api/planning/codex/preview", payload
                )

        self.assertEqual(status, 500, data)
        self.assertEqual(data, {"ok": False, "error": "internal error"})
        diagnostics = stderr.getvalue()
        self.assertIn("POST", diagnostics)
        self.assertIn("/api/planning/codex/preview", diagnostics)
        self.assertIn("RuntimeError", diagnostics)
        self.assertRegex(
            diagnostics,
            r"server\.py:\d+(?: in [A-Za-z_][A-Za-z0-9_]*)?",
            "日志必须至少包含一个不展开局部变量的堆栈位置",
        )
        for secret in (
            exception_message,
            "EXCEPTION_MESSAGE_MUST_NOT_LEAK",
            "Authorization",
            self.token,
            "REQUEST_BODY_MUST_NOT_LEAK",
            "private.person@example.test",
            "Password-Must-Not-Leak",
            "body-token-must-not-leak",
        ):
            self.assertNotIn(secret, diagnostics)

    def test_postgres_style_connection_is_pinged_before_register_and_preview(self):
        register_db = _PingRequiredConnection(self.conn)
        server.DB = register_db
        status, data = self.request(
            "POST",
            "/api/register",
            {"email": "ping-register@example.com", "password": "password"},
            token=False,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(register_db.ping_calls, 1)

        preview_db = _PingRequiredConnection(self.conn)
        server.DB = preview_db
        status, data = self.request(
            "POST", "/api/planning/codex/preview", self.payload()
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(preview_db.ping_calls, 1)

    def test_concurrent_identical_apply_creates_only_one_plan_and_todo_set(self):
        payload = self.payload(
            items=[self.item("one", "并发一"), self.item("two", "并发二")]
        )
        barrier = threading.Barrier(3)

        def submit():
            barrier.wait(timeout=5)
            return self.request("POST", "/api/planning/codex/apply", payload)

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: submit(), range(3)))
        self.assertTrue(any(status == 200 for status, _ in results), results)
        self.assertTrue(all(status in (200, 409) for status, _ in results), results)
        self.assertEqual(self.table_count("daily_plans"), 1)
        self.assertEqual(self.table_count("daily_plan_items"), 2)
        self.assertEqual(self.table_count("todos"), 2)
        client_ids = {
            row["client_id"]
            for row in self.conn.execute(
                "SELECT client_id FROM todos WHERE owner_user_id = ?", (self.user_id,)
            )
        }
        self.assertEqual(len(client_ids), 2)

    def test_failed_sqlite_apply_does_not_roll_back_an_unrelated_api_write(self):
        entered_transaction = threading.Event()
        release_transaction = threading.Event()
        original_preview = server.preview_codex_plan

        def pause_preview(*args, **kwargs):
            result = original_preview(*args, **kwargs)
            if kwargs.get("normalized"):
                entered_transaction.set()
                self.assertTrue(release_transaction.wait(timeout=5))
            return result

        self.conn.execute(
            """
            CREATE TRIGGER fail_paused_codex_apply
            BEFORE INSERT ON todos
            WHEN NEW.title = 'ROLLBACK_AFTER_PAUSE'
            BEGIN
              SELECT RAISE(ABORT, 'injected plan failure after pause');
            END
            """
        )
        plan = self.payload(items=[self.item("boom", "ROLLBACK_AFTER_PAUSE")])

        with patch.object(server, "preview_codex_plan", side_effect=pause_preview):
            with ThreadPoolExecutor(max_workers=2) as pool:
                apply_future = pool.submit(
                    self.request, "POST", "/api/planning/codex/apply", plan
                )
                self.assertTrue(entered_transaction.wait(timeout=5))
                unrelated_future = pool.submit(
                    self.request,
                    "POST",
                    "/api/todos",
                    {"clientId": "unrelated-during-plan", "title": "独立请求"},
                )
                time.sleep(0.1)
                self.assertFalse(
                    unrelated_future.done(),
                    "共享 SQLite 连接上的其它请求必须等待计划事务结束",
                )
                release_transaction.set()
                apply_result = apply_future.result(timeout=5)
                unrelated = unrelated_future.result(timeout=5)

        self.assertEqual(unrelated[0], 200, unrelated)
        self.assertIn(apply_result[0], (409, 500), apply_result)
        persisted = self.conn.execute(
            "SELECT title FROM todos WHERE owner_user_id = ? AND client_id = ?",
            (self.user_id, "unrelated-during-plan"),
        ).fetchone()
        self.assertIsNotNone(
            persisted,
            "已返回 200 的普通 API 写入不得被另一个请求的计划事务回滚",
        )

    def test_cross_owner_plan_item_is_conflict_and_cannot_update_foreign_todo(self):
        self.apply_ok(self.payload(items=[self.item("owned-key", "原始标题")]))
        now = server._utc_now_iso()
        foreign_todo_id = int(
            self.conn.execute(
                """
                INSERT INTO todos(
                  owner_user_id, client_id, title, note, urgency, repeat_rule,
                  reminder_minutes, due_at, done, done_at, deleted_at, archived_at,
                  created_at, updated_at
                ) VALUES (?, 'foreign-linked', '原始标题', '', 1, 'none', NULL,
                          NULL, 0, NULL, NULL, NULL, ?, ?)
                """,
                (self.other_user_id, now, now),
            ).lastrowid
        )
        self.conn.execute(
            """
            UPDATE daily_plan_items
            SET todo_id = ?
            WHERE daily_plan_id = (
              SELECT id FROM daily_plans
              WHERE owner_user_id = ? AND source = 'codex' AND plan_date = '2026-07-13'
            ) AND source_key = 'owned-key'
            """,
            (foreign_todo_id, self.user_id),
        )
        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[self.item("owned-key", "不得写入他人任务", note="越权")],
        )

        preview_status, preview = self.request(
            "POST", "/api/planning/codex/preview", v2
        )
        apply_status, applied = self.request(
            "POST", "/api/planning/codex/apply", v2
        )
        foreign = self.conn.execute(
            "SELECT title, note FROM todos WHERE id = ? AND owner_user_id = ?",
            (foreign_todo_id, self.other_user_id),
        ).fetchone()

        self.assertEqual(preview_status, 200, preview)
        self.assertEqual(preview["actions"][0]["action"], "conflict", preview)
        self.assertEqual(apply_status, 409, applied)
        self.assertEqual(applied.get("code"), "PLAN_NOT_APPLICABLE", applied)
        self.assertEqual(dict(foreign), {"title": "原始标题", "note": ""})

    def test_carryover_candidates_only_use_latest_prior_day_and_current_account(self):
        self.apply_ok(
            self.payload(
                plan_date="2026-07-11",
                revision="day-11",
                items=[self.item("older-only", "更早任务", 40)],
            )
        )
        self.apply_ok(
            self.payload(
                plan_date="2026-07-12",
                revision="day-12",
                items=[
                    self.item("carry-me", "最近未完成", 30),
                    self.item("latest-only", "最近另一项", 25),
                ],
            )
        )
        self.apply_ok(
            self.payload(
                plan_date="2026-07-12",
                revision="other-day-12",
                items=[self.item("other-private", "他人任务", 50)],
            ),
            token=self.other_token,
        )
        before = {
            row["source_key"]: row["linked_todo_id"]
            for row in self.plan_item_rows("2026-07-12")
        }
        day_13 = self.payload(
            plan_date="2026-07-13",
            revision="day-13",
            items=[self.item("today", "今天任务", 20)],
        )
        preview = self.preview_ok(day_13)
        self.assertEqual(preview["plan"]["plannedMinutes"], 20)
        self.assertEqual(preview["plan"]["remainingMinutes"], 100)
        self.assertEqual(
            {candidate["sourceKey"] for candidate in preview["carryoverCandidates"]},
            {"carry-me", "latest-only"},
        )
        self.assertNotIn(
            "older-only",
            {candidate["sourceKey"] for candidate in preview["carryoverCandidates"]},
        )
        self.assertNotIn(
            "other-private",
            {candidate["sourceKey"] for candidate in preview["carryoverCandidates"]},
        )
        self.assertEqual(self.table_count("daily_plans"), 3)
        self.assertEqual(
            before,
            {
                row["source_key"]: row["linked_todo_id"]
                for row in self.plan_item_rows("2026-07-12")
            },
        )

    def test_explicit_cross_day_carryover_reuses_active_todo(self):
        self.apply_ok(
            self.payload(
                plan_date="2026-07-12",
                revision="day-12",
                items=[self.item("carry-me", "顺延任务", 30)],
            )
        )
        original = self.row_by_key("2026-07-12", "carry-me")
        day_13 = self.payload(
            plan_date="2026-07-13",
            revision="day-13",
            items=[self.item("carry-me", "顺延任务", 30)],
        )
        preview = self.preview_ok(day_13)
        self.assertTrue(preview["canApply"])
        self.assertEqual(preview["actions"][0]["action"], "carryover")
        self.assertEqual(preview["counts"]["carryover"], 1)
        self.assertEqual(preview["carryoverCandidates"], [])

        applied = self.apply_ok(day_13)
        self.assertEqual(applied["counts"]["created"], 0)
        self.assertEqual(applied["counts"]["carriedOver"], 1)
        carried = self.row_by_key("2026-07-13", "carry-me")
        self.assertEqual(carried["linked_todo_id"], original["linked_todo_id"])
        self.assertEqual(carried["client_id"], original["client_id"])
        self.assertEqual(self.table_count("todos"), 1)

    def test_closed_cross_day_key_conflicts_until_caller_uses_new_key(self):
        self.apply_ok(
            self.payload(
                plan_date="2026-07-12",
                revision="day-12",
                items=[self.item("closed-key", "旧工作", 30)],
            )
        )
        old = self.row_by_key("2026-07-12", "closed-key")
        now = server._utc_now_iso()
        self.conn.execute(
            """
            UPDATE todos
            SET done = 1, done_at = ?, archived_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, now, old["linked_todo_id"]),
        )
        same_key = self.payload(
            plan_date="2026-07-13",
            revision="day-13",
            items=[self.item("closed-key", "试图重开", 30)],
        )
        preview = self.preview_ok(same_key)
        self.assertFalse(preview["canApply"])
        self.assertEqual(preview["actions"][0]["action"], "conflict")
        status, data = self.request(
            "POST", "/api/planning/codex/apply", same_key
        )
        self.assertEqual(status, 409, data)
        self.assertEqual(data.get("code"), "PLAN_NOT_APPLICABLE")

        new_key = self.payload(
            plan_date="2026-07-13",
            revision="day-13-new",
            items=[self.item("new-work-key", "新的独立工作", 30)],
        )
        self.assertEqual(self.preview_ok(new_key)["actions"][0]["action"], "create")
        self.apply_ok(new_key)
        self.assertEqual(self.table_count("todos"), 2)
        old_after = self.conn.execute(
            "SELECT done, archived_at FROM todos WHERE id = ?",
            (old["linked_todo_id"],),
        ).fetchone()
        self.assertEqual(old_after["done"], 1)
        self.assertIsNotNone(old_after["archived_at"])

    def test_get_empty_plan_and_safe_context_with_todo_status_and_candidates(self):
        status, empty = self.request(
            "GET", "/api/planning/codex?date=2026-07-10&source=codex"
        )
        self.assertEqual(status, 200, empty)
        self.assertTrue(empty["ok"])
        self.assertIsNone(empty["plan"])
        self.assertEqual(empty["carryoverCandidates"], [])
        self.assertIn("2026-07-10", empty["contextText"])

        self.apply_ok(
            self.payload(
                plan_date="2026-07-12",
                revision="day-12",
                items=[self.item("candidate", "待确认顺延", 25)],
            )
        )
        self.apply_ok(
            self.payload(
                plan_date="2026-07-13",
                revision="day-13",
                items=[
                    self.item(
                        "today",
                        "今日执行",
                        30,
                        note="<script>只是文本</script>",
                        start="19:00",
                    )
                ],
            )
        )
        status, current = self.request(
            "GET", "/api/planning/codex?date=2026-07-13&source=codex"
        )
        self.assertEqual(status, 200, current)
        plan = current["plan"]
        self.assertEqual(plan["source"], "codex")
        self.assertEqual(plan["planDate"], "2026-07-13")
        self.assertEqual(plan["revision"], "day-13")
        self.assertEqual(plan["capacityMinutes"], 120)
        self.assertEqual(plan["plannedMinutes"], 30)
        self.assertEqual(plan["items"][0]["state"], "active")
        self.assertFalse(plan["items"][0]["todo"]["done"])
        self.assertIsNone(plan["items"][0]["todo"]["deletedAt"])
        self.assertEqual(
            [candidate["sourceKey"] for candidate in current["carryoverCandidates"]],
            ["candidate"],
        )

        context = current["contextText"]
        for expected in (
            "2026-07-13",
            "day-13",
            "30/120",
            "今日执行",
            "待确认顺延",
        ):
            self.assertIn(expected, context)
        lowered = context.lower()
        for secret in (
            self.token.lower(),
            "authorization",
            "password",
            "todo_signing_secret",
            "reset token",
        ):
            self.assertNotIn(secret, lowered)

        status, other = self.request(
            "GET",
            "/api/planning/codex?date=2026-07-13&source=codex",
            token=self.other_token,
        )
        self.assertEqual(status, 200, other)
        self.assertIsNone(other["plan"])
        self.assertEqual(other["carryoverCandidates"], [])

    def test_plan_todo_sync_pull_offline_push_and_duplicate_push_stay_compatible(self):
        t1 = "2026-07-13T01:00:00+00:00"
        t2 = "2026-07-13T02:00:00+00:00"
        t3 = "2026-07-13T03:00:00+00:00"
        payload = self.payload(
            items=[
                self.item(
                    "sync-key",
                    "计划生成任务",
                    note="原备注",
                    urgency=1,
                    due_at="2026-07-20T12:00:00+08:00",
                )
            ]
        )
        with patch.object(server, "_utc_now_iso", return_value=t1):
            self.apply_ok(payload)
        plan_row = self.row_by_key("2026-07-13", "sync-key")
        client_id = plan_row["client_id"]

        status, pulled = self.request(
            "GET",
            f"/api/sync/pull?since={quote('1970-01-01T00:00:00+00:00', safe='')}",
        )
        self.assertEqual(status, 200, pulled)
        sync_todo = next(todo for todo in pulled["todos"] if todo["clientId"] == client_id)
        self.assertEqual(
            set(sync_todo),
            {
                "clientId",
                "title",
                "note",
                "urgency",
                "repeatRule",
                "reminderMinutes",
                "dueAt",
                "done",
                "doneAt",
                "deletedAt",
                "createdAt",
                "updatedAt",
            },
        )
        self.assertTrue(
            {
                "sourceKey",
                "planDate",
                "plannedStart",
                "plannedMinutes",
                "revision",
            }.isdisjoint(sync_todo)
        )

        offline = {
            "todos": [
                {
                    "clientId": client_id,
                    "title": "离线手工标题",
                    "note": "离线备注",
                    "urgency": 3,
                    "repeatRule": "none",
                    "reminderMinutes": None,
                    "dueAt": "2026-07-22T10:00:00+08:00",
                    "done": False,
                    "updatedAt": t2,
                }
            ],
            "subtasks": [],
        }
        with patch.object(server, "_utc_now_iso", return_value=t2):
            status, pushed = self.request("POST", "/api/sync/push", offline)
        self.assertEqual(status, 200, pushed)
        with patch.object(server, "_utc_now_iso", return_value=t3):
            status, repeated = self.request("POST", "/api/sync/push", offline)
        self.assertEqual(status, 200, repeated)
        self.assertEqual(
            self.table_count(
                "todos", "WHERE owner_user_id = ? AND client_id = ?", (self.user_id, client_id)
            ),
            1,
        )
        changed = self.row_by_key("2026-07-13", "sync-key")
        self.assertEqual(changed["todo_title"], "离线手工标题")
        self.assertEqual(changed["todo_note"], "离线备注")
        self.assertEqual(changed["todo_urgency"], 3)
        self.assertEqual(changed["todo_updated_at"], t3)

        status, delta = self.request(
            "GET", f"/api/sync/pull?since={quote(t1, safe='')}"
        )
        self.assertEqual(status, 200, delta)
        matching = [todo for todo in delta["todos"] if todo["clientId"] == client_id]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["title"], "离线手工标题")
        self.assertEqual(matching[0]["updatedAt"], t3)

        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[self.item("sync-key", "Codex 试图覆盖", note="新备注", urgency=2)],
        )
        preview = self.preview_ok(v2)
        self.assertEqual(preview["actions"][0]["action"], "protected")
        self.assertTrue(
            {"title", "note", "urgency"}.issubset(
                set(preview["actions"][0]["protectedFields"])
            )
        )

    def test_sync_updated_at_catchup_tombstone_and_repeated_delete_keep_plan_link(self):
        t1 = "2026-07-13T01:00:00+00:00"
        t2 = "2026-07-13T02:00:00+00:00"
        t3 = "2026-07-13T03:00:00+00:00"
        t4 = "2026-07-13T04:00:00+00:00"
        v1 = self.payload(items=[self.item("sync-key", "版本一")])
        with patch.object(server, "_utc_now_iso", return_value=t1):
            self.apply_ok(v1)
        client_id = self.row_by_key("2026-07-13", "sync-key")["client_id"]
        v2 = self.payload(
            revision="v2",
            base_revision="v1",
            items=[self.item("sync-key", "版本二")],
        )
        with patch.object(server, "_utc_now_iso", return_value=t2):
            self.apply_ok(v2)
        status, caught_up = self.request(
            "GET", f"/api/sync/pull?since={quote(t1, safe='')}"
        )
        self.assertEqual(status, 200, caught_up)
        changed = [todo for todo in caught_up["todos"] if todo["clientId"] == client_id]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["title"], "版本二")
        self.assertEqual(changed[0]["updatedAt"], t2)

        tombstone = {
            "todos": [
                {
                    "clientId": client_id,
                    "deleted": True,
                    "deletedAt": t3,
                    "updatedAt": t3,
                }
            ],
            "subtasks": [],
        }
        with patch.object(server, "_utc_now_iso", return_value=t3):
            status, data = self.request("POST", "/api/sync/push", tombstone)
        self.assertEqual(status, 200, data)
        with patch.object(server, "_utc_now_iso", return_value=t4):
            status, data = self.request("POST", "/api/sync/push", tombstone)
        self.assertEqual(status, 200, data)
        self.assertEqual(
            self.table_count(
                "todos", "WHERE owner_user_id = ? AND client_id = ?", (self.user_id, client_id)
            ),
            1,
        )

        status, pulled = self.request(
            "GET", f"/api/sync/pull?since={quote(t2, safe='')}"
        )
        self.assertEqual(status, 200, pulled)
        deleted = [todo for todo in pulled["todos"] if todo["clientId"] == client_id]
        self.assertEqual(len(deleted), 1)
        self.assertEqual(deleted[0]["deletedAt"], t4)
        self.assertEqual(deleted[0]["updatedAt"], t4)

        status, current = self.request(
            "GET", "/api/planning/codex?date=2026-07-13&source=codex"
        )
        self.assertEqual(status, 200, current)
        self.assertEqual(current["plan"]["items"][0]["todo"]["deletedAt"], t4)
        v3 = self.payload(
            revision="v3",
            base_revision="v2",
            items=[self.item("sync-key", "不能恢复")],
        )
        preview = self.preview_ok(v3)
        self.assertFalse(preview["canApply"])
        self.assertEqual(preview["actions"][0]["action"], "conflict")


if __name__ == "__main__":
    unittest.main()

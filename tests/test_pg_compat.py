import threading
import unittest

import pg_compat


class _FakeTransaction:
    def __init__(self):
        self.entered = False
        self.exited = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, tb):
        self.exited = True
        return False


class _FakePsycopgConnection:
    def __init__(self):
        self.scope = _FakeTransaction()

    def transaction(self):
        return self.scope


class _RecordingCursor:
    description = ("lock",)
    rowcount = 1

    def fetchall(self):
        return []


class _RecordingPsycopgConnection:
    def __init__(self):
        self.in_transaction = False
        self.calls = []

    class _Scope:
        def __init__(self, owner):
            self.owner = owner

        def __enter__(self):
            self.owner.in_transaction = True

        def __exit__(self, exc_type, exc, tb):
            self.owner.in_transaction = False
            return False

    def transaction(self):
        return self._Scope(self)

    def execute(self, query, params=()):
        self.calls.append((query, tuple(params), self.in_transaction))
        return _RecordingCursor()


class PgCompatContractTests(unittest.TestCase):
    def test_result_exposes_rowcount_for_existing_bulk_callers(self):
        result = pg_compat._Result([], None, 4)

        self.assertEqual(result.rowcount, 4)

    def test_atomic_uses_psycopg_transaction_and_allows_nested_execute_lock(self):
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._conn = _FakePsycopgConnection()
        conn._lock = threading.RLock()

        with conn.atomic():
            acquired = conn._lock.acquire(blocking=False)
            self.assertTrue(acquired)
            if acquired:
                conn._lock.release()

        self.assertTrue(conn._conn.scope.entered)
        self.assertTrue(conn._conn.scope.exited)

    def test_advisory_lock_uses_transaction_scoped_postgres_lock(self):
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._conn = _RecordingPsycopgConnection()
        conn._lock = threading.RLock()

        with conn.atomic():
            conn.advisory_xact_lock("daily-plan", 73, "codex", "2026-07-13")

        self.assertEqual(len(conn._conn.calls), 1)
        query, params, inside_transaction = conn._conn.calls[0]
        self.assertTrue(inside_transaction)
        self.assertIn("pg_advisory_xact_lock", query.lower())
        scope_text = "|".join(str(value) for value in params)
        self.assertIn("73", scope_text)
        self.assertIn("codex", scope_text)
        self.assertIn("2026-07-13", scope_text)


if __name__ == "__main__":
    unittest.main()

import threading
import unittest
from unittest.mock import patch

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


class _PingConnection:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.closed = False
        self.broken = False
        self.close_called = False
        self.calls = []

    def execute(self, query, params=()):
        self.calls.append((query, tuple(params)))
        if self.fail:
            raise pg_compat.psycopg.OperationalError("stale connection")
        return _RecordingCursor()

    def close(self):
        self.close_called = True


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

    def test_ping_reconnects_once_after_operational_error(self):
        stale = _PingConnection(fail=True)
        replacement = _PingConnection()
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._dsn = "postgresql://example.invalid/app"
        conn._conn = stale
        conn._lock = threading.RLock()

        with patch.object(pg_compat.psycopg, "connect", return_value=replacement) as connect:
            conn.ping()

        self.assertTrue(stale.close_called)
        connect.assert_called_once_with(
            conn._dsn,
            autocommit=True,
            row_factory=pg_compat.dict_row,
        )
        self.assertEqual(replacement.calls, [("SELECT 1", ())])

    def test_ping_propagates_second_connection_failure(self):
        stale = _PingConnection(fail=True)
        replacement = _PingConnection(fail=True)
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._dsn = "postgresql://example.invalid/app"
        conn._conn = stale
        conn._lock = threading.RLock()

        with patch.object(pg_compat.psycopg, "connect", return_value=replacement):
            with self.assertRaises(pg_compat.psycopg.OperationalError):
                conn.ping()

    def test_ping_propagates_reconnect_failure(self):
        stale = _PingConnection(fail=True)
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._dsn = "postgresql://example.invalid/app"
        conn._conn = stale
        conn._lock = threading.RLock()

        reconnect_error = pg_compat.psycopg.OperationalError("database unavailable")
        with patch.object(
            pg_compat.psycopg, "connect", side_effect=reconnect_error
        ) as connect:
            with self.assertRaises(pg_compat.psycopg.OperationalError) as raised:
                conn.ping()

        self.assertIs(raised.exception, reconnect_error)
        connect.assert_called_once()

    def test_ping_inside_atomic_never_reconnects_into_autocommit(self):
        transactional = _RecordingPsycopgConnection()
        transactional.closed = False
        transactional.broken = False
        replacement = _PingConnection()
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._dsn = "postgresql://example.invalid/app"
        conn._conn = transactional
        conn._lock = threading.RLock()

        ping_error = pg_compat.psycopg.OperationalError("connection lost")
        with patch.object(transactional, "execute", side_effect=ping_error):
            with patch.object(
                pg_compat.psycopg, "connect", return_value=replacement
            ) as connect:
                with self.assertRaises(pg_compat.psycopg.OperationalError) as raised:
                    with conn.atomic():
                        conn.ping()

        self.assertIs(raised.exception, ping_error)
        connect.assert_not_called()
        self.assertEqual(replacement.calls, [])
        self.assertFalse(transactional.in_transaction)

    def test_connection_loss_inside_atomic_never_reconnects_into_autocommit(self):
        transactional = _RecordingPsycopgConnection()
        transactional.closed = False
        transactional.broken = False
        replacement = _PingConnection()
        conn = pg_compat.PgConnection.__new__(pg_compat.PgConnection)
        conn._dsn = "postgresql://example.invalid/app"
        conn._conn = transactional
        conn._lock = threading.RLock()

        with patch.object(pg_compat.psycopg, "connect", return_value=replacement) as connect:
            with self.assertRaises(pg_compat.psycopg.OperationalError):
                with conn.atomic():
                    transactional.broken = True
                    conn.execute("UPDATE todos SET title = ? WHERE id = ?", ("x", 1))

        connect.assert_not_called()
        self.assertEqual(replacement.calls, [])
        self.assertFalse(transactional.in_transaction)


if __name__ == "__main__":
    unittest.main()

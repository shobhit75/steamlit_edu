"""SQLite access. One short-lived connection per operation; writes are serialised."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).parent


def db_path() -> str:
    return os.getenv("EDUSPHERE_DB", str(HERE.parent / "edusphere.db"))


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction():
    """All-or-nothing write. BEGIN IMMEDIATE takes the write lock up front, so limits hold under concurrency."""
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def query(sql: str, params: tuple = ()) -> list[dict]:
    conn = _connect()
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _statements(script: str):
    buffer = ""
    for line in script.splitlines(keepends=True):
        if line.lstrip().startswith("--"):
            continue
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""


def init_db() -> None:
    """Create the schema and seed it once. Safe to call repeatedly."""
    with transaction() as conn:
        for statement in _statements((HERE / "schema.sql").read_text()):
            conn.execute(statement)
        if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            for statement in _statements((HERE / "seed.sql").read_text()):
                conn.execute(statement)

"""SQLite persistence for sessions, messages, and follow-up tasks.

A single file database keeps the demo deployable on one small instance: no
managed database is needed for the first version. Swapping in a managed RDS
instance later means reimplementing this class against the same three methods
the API already calls; nothing above this layer knows about SQLite.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT,
    latency_ms INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    detail TEXT,
    status TEXT NOT NULL,
    due TEXT,
    created_at TEXT NOT NULL,
    done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, created_at);
"""

MAX_MESSAGES_PER_READ = 100


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def init(self):
        with self._connect() as connection:
            connection.executescript(SCHEMA)
        return self

    def healthy(self):
        try:
            with self._connect() as connection:
                connection.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    # --- sessions and messages -------------------------------------------
    def ensure_session(self, session_id=None):
        sid = session_id or str(uuid4())
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO sessions(id, created_at, last_seen_at) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET last_seen_at=excluded.last_seen_at",
                (sid, now, now),
            )
        return sid

    def append_message(self, session_id, role, content, *, model=None, latency_ms=None):
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO messages(session_id, role, content, model, latency_ms, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (session_id, role, content, model, latency_ms, _now()),
            )

    def messages(self, session_id, limit=MAX_MESSAGES_PER_READ):
        capped = max(1, min(int(limit), MAX_MESSAGES_PER_READ))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, content, model, latency_ms, created_at FROM messages "
                "WHERE session_id=? ORDER BY id DESC LIMIT ?",
                (session_id, capped),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    # --- follow-up tasks --------------------------------------------------
    def create_task(self, title, detail=None, due=None):
        task_id = str(uuid4())
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO tasks(id, title, detail, status, due, created_at) "
                "VALUES(?,?,?,'open',?,?)",
                (task_id, title, detail, due, _now()),
            )
        return task_id

    def list_tasks(self, status=None, limit=50):
        capped = max(1, min(int(limit), 200))
        query = "SELECT id, title, detail, status, due, created_at, done_at FROM tasks"
        params = ()
        if status:
            query += " WHERE status=?"
            params = (status,)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        with self._connect() as connection:
            rows = connection.execute(query, params + (capped,)).fetchall()
        return [dict(row) for row in rows]

    def complete_task(self, task_id):
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE tasks SET status='done', done_at=? WHERE id=? AND status='open'",
                (_now(), task_id),
            )
            return cursor.rowcount == 1

    # --- counters ---------------------------------------------------------
    def stats(self):
        with self._connect() as connection:
            sessions = connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            messages = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            open_tasks = connection.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='open'").fetchone()[0]
            done_tasks = connection.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='done'").fetchone()[0]
        return {"sessions": sessions, "messages": messages,
                "tasks_open": open_tasks, "tasks_done": done_tasks}

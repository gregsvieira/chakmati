from __future__ import annotations

"""Who the Chakmati chats with on its own, plus a small log of what it sent (the same SQLite file as everything else). The log keeps no message text."""

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass

from chakmati.features.autochat.models import Contact, contact_body, parse_contact


@dataclass(frozen=True)
class Entry:
    id: str
    contact: Contact
    enabled: bool
    created_at: float


class AutoChatStore:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(
            """CREATE TABLE IF NOT EXISTS autochat_contacts (
                 id TEXT PRIMARY KEY, chat_id TEXT NOT NULL UNIQUE, spec TEXT NOT NULL, enabled INTEGER NOT NULL, created_at REAL NOT NULL
               );
               CREATE TABLE IF NOT EXISTS autochat_log (
                 id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL, at REAL NOT NULL
               );
               CREATE INDEX IF NOT EXISTS autochat_log_by_contact ON autochat_log (contact_id, at);
               CREATE TABLE IF NOT EXISTS autochat_seen (contact_id TEXT PRIMARY KEY, message_id TEXT NOT NULL);
               CREATE TABLE IF NOT EXISTS autochat_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);"""
        )
        self._db.commit()

    @staticmethod
    def _entry(row: sqlite3.Row) -> Entry:
        return Entry(row["id"], parse_contact(json.loads(row["spec"])), bool(row["enabled"]), row["created_at"])

    def add(self, contact: Contact, now: float) -> Entry:
        entry_id = uuid.uuid4().hex
        with self._lock:
            self._db.execute("INSERT INTO autochat_contacts (id, chat_id, spec, enabled, created_at) VALUES (?,?,?,?,?)",
                             (entry_id, contact.chat_id, json.dumps(contact_body(contact), ensure_ascii=False), 1, now))
            self._db.commit()
        return self.get(entry_id)  # type: ignore[return-value]

    def update(self, entry_id: str, contact: Contact) -> Entry | None:
        with self._lock:
            cur = self._db.execute("UPDATE autochat_contacts SET spec = ? WHERE id = ?", (json.dumps(contact_body(contact), ensure_ascii=False), entry_id))
            self._db.commit()
        return self.get(entry_id) if cur.rowcount == 1 else None

    def get(self, entry_id: str) -> Entry | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM autochat_contacts WHERE id = ?", (entry_id,)).fetchone()
        return self._entry(row) if row else None

    def by_chat(self, chat_id: str) -> Entry | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM autochat_contacts WHERE chat_id = ?", (chat_id,)).fetchone()
        return self._entry(row) if row else None

    def list(self, enabled_only: bool = False) -> list[Entry]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM autochat_contacts WHERE enabled = 1 ORDER BY created_at" if enabled_only else "SELECT * FROM autochat_contacts ORDER BY created_at").fetchall()
        return [self._entry(r) for r in rows]

    def set_enabled(self, entry_id: str, enabled: bool) -> bool:
        with self._lock:
            cur = self._db.execute("UPDATE autochat_contacts SET enabled = ? WHERE id = ?", (1 if enabled else 0, entry_id))
            self._db.commit()
            return cur.rowcount == 1

    def delete(self, entry_id: str) -> bool:
        with self._lock:
            self._db.execute("DELETE FROM autochat_log WHERE contact_id = ?", (entry_id,))
            self._db.execute("DELETE FROM autochat_seen WHERE contact_id = ?", (entry_id,))
            cur = self._db.execute("DELETE FROM autochat_contacts WHERE id = ?", (entry_id,))
            self._db.commit()
            return cur.rowcount == 1

    # ---- the last message of theirs that was dealt with (answered, or judged not to need an answer): the same message is never answered twice
    def seen(self, entry_id: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT message_id FROM autochat_seen WHERE contact_id = ?", (entry_id,)).fetchone()
        return row["message_id"] if row else None

    def mark_seen(self, entry_id: str, message_id: str) -> None:
        with self._lock:
            self._db.execute("INSERT INTO autochat_seen (contact_id, message_id) VALUES (?, ?) ON CONFLICT(contact_id) DO UPDATE SET message_id = excluded.message_id", (entry_id, message_id))
            self._db.commit()

    # ---- the log: only what went out counts toward the limits; a failed attempt is logged and counts for nothing
    def record(self, entry_id: str, kind: str, outcome: str, now: float) -> None:
        with self._lock:
            self._db.execute("INSERT INTO autochat_log (contact_id, kind, outcome, at) VALUES (?,?,?,?)", (entry_id, kind, outcome, now))
            self._db.commit()

    def sent_since(self, entry_id: str, since: float) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM autochat_log WHERE contact_id = ? AND outcome = 'ok' AND at >= ?", (entry_id, since)).fetchone()
        return row["n"]

    def last_sent(self, entry_id: str, kind: str | None = None) -> float | None:
        with self._lock:
            if kind:
                row = self._db.execute("SELECT MAX(at) AS at FROM autochat_log WHERE contact_id = ? AND outcome = 'ok' AND kind = ?", (entry_id, kind)).fetchone()
            else:
                row = self._db.execute("SELECT MAX(at) AS at FROM autochat_log WHERE contact_id = ? AND outcome = 'ok'", (entry_id,)).fetchone()
        return row["at"] if row and row["at"] is not None else None

    def last_attempt(self, entry_id: str, kind: str) -> float | None:
        """The last time something of this kind was tried, sent or not: a failing model must not be hammered every minute."""
        with self._lock:
            row = self._db.execute("SELECT MAX(at) AS at FROM autochat_log WHERE contact_id = ? AND kind = ?", (entry_id, kind)).fetchone()
        return row["at"] if row and row["at"] is not None else None

    def recent(self, entry_id: str, limit: int = 30) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT kind, outcome, at FROM autochat_log WHERE contact_id = ? ORDER BY id DESC LIMIT ?", (entry_id, limit)).fetchall()
        return [dict(r) for r in rows]

    # ---- the master switch: paused, nothing is sent to anyone
    @property
    def paused(self) -> bool:
        with self._lock:
            row = self._db.execute("SELECT value FROM autochat_state WHERE key = 'paused'").fetchone()
        return bool(row) and row["value"] == "1"

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._db.execute("INSERT INTO autochat_state (key, value) VALUES ('paused', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", ("1" if paused else "0",))
            self._db.commit()

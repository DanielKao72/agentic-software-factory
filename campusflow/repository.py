from __future__ import annotations

import sqlite3
from pathlib import Path

from .domain import Event, Registration


class SQLiteCampusFlowRepository:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = db_path
        self.connection = sqlite3.connect(str(db_path), check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self._create_schema()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                capacity INTEGER NOT NULL,
                owner_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                user_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                FOREIGN KEY(event_id) REFERENCES events(id)
            );
            CREATE TABLE IF NOT EXISTS event_priorities (
                event_id INTEGER NOT NULL,
                user_id TEXT NOT NULL,
                PRIMARY KEY(event_id, user_id),
                FOREIGN KEY(event_id) REFERENCES events(id)
            );
            """
        )
        self.connection.commit()

    def create_event(
        self,
        title: str,
        capacity: int,
        owner_id: str,
        priority_user_ids: list[str] | None = None,
    ) -> Event:
        cursor = self.connection.execute(
            "INSERT INTO events(title, capacity, owner_id) VALUES (?, ?, ?)",
            (title, capacity, owner_id),
        )
        event_id = int(cursor.lastrowid)
        if priority_user_ids:
            seen = set()
            for uid in priority_user_ids:
                if uid not in seen:
                    seen.add(uid)
                    self.connection.execute(
                        "INSERT OR IGNORE INTO event_priorities(event_id, user_id) VALUES (?, ?)",
                        (event_id, uid),
                    )
        self.connection.commit()
        return Event(event_id, title, capacity, owner_id)

    def get_event(self, event_id: int) -> Event | None:
        row = self.connection.execute(
            "SELECT id, title, capacity, owner_id FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        if row is None:
            return None
        return Event(row["id"], row["title"], row["capacity"], row["owner_id"])

    def list_events(self) -> list[Event]:
        rows = self.connection.execute(
            "SELECT id, title, capacity, owner_id FROM events ORDER BY id"
        ).fetchall()
        return [Event(r["id"], r["title"], r["capacity"], r["owner_id"]) for r in rows]

    def add_registration(
        self, event_id: int, user_id: str, status: str = "ACTIVE"
    ) -> Registration:
        self.connection.execute(
            "INSERT INTO registrations(event_id, user_id, status) VALUES (?, ?, ?)",
            (event_id, user_id, status),
        )
        self.connection.commit()
        return Registration(event_id, user_id, status)

    def count_registrations(self, event_id: int) -> int:
        row = self.connection.execute(
            "SELECT COUNT(*) AS count FROM registrations "
            "WHERE event_id = ? AND status = 'ACTIVE'",
            (event_id,),
        ).fetchone()
        return int(row["count"])

    def has_registration(self, event_id: int, user_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM registrations WHERE event_id = ? AND user_id = ? LIMIT 1",
            (event_id, user_id),
        ).fetchone()
        return row is not None

    def get_registration(self, event_id: int, user_id: str) -> Registration | None:
        row = self.connection.execute(
            "SELECT event_id, user_id, status FROM registrations "
            "WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        ).fetchone()
        if row is None:
            return None
        return Registration(row["event_id"], row["user_id"], row["status"])

    def remove_registration(self, event_id: int, user_id: str) -> bool:
        cursor = self.connection.execute(
            "DELETE FROM registrations WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        )
        self.connection.commit()
        return cursor.rowcount > 0

    def get_priority_user_ids(self, event_id: int) -> set[str]:
        rows = self.connection.execute(
            "SELECT user_id FROM event_priorities WHERE event_id = ?",
            (event_id,),
        ).fetchall()
        return {r["user_id"] for r in rows}

    def promote_next_waitlisted(self, event_id: int) -> Registration | None:
        priority_users = self.get_priority_user_ids(event_id)
        rows = self.connection.execute(
            "SELECT id, event_id, user_id FROM registrations "
            "WHERE event_id = ? AND status = 'WAITLISTED' "
            "ORDER BY id ASC",
            (event_id,),
        ).fetchall()
        if not rows:
            return None

        # Find first priority user in FIFO order, or absolute first
        # (FIFO) if no priority users in waitlist
        chosen_row = None
        for r in rows:
            if r["user_id"] in priority_users:
                chosen_row = r
                break
        if chosen_row is None:
            chosen_row = rows[0]

        reg_id = chosen_row["id"]
        self.connection.execute(
            "UPDATE registrations SET status = 'ACTIVE' WHERE id = ?",
            (reg_id,),
        )
        self.connection.commit()
        return Registration(chosen_row["event_id"], chosen_row["user_id"], "ACTIVE")

    def list_registrations(self, event_id: int) -> list[Registration]:
        rows = self.connection.execute(
            "SELECT event_id, user_id, status FROM registrations "
            "WHERE event_id = ? ORDER BY id",
            (event_id,),
        ).fetchall()
        return [Registration(r["event_id"], r["user_id"], r["status"]) for r in rows]

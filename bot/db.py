from pathlib import Path

import aiosqlite


SCHEMA = """
    CREATE TABLE IF NOT EXISTS scheduler_targets (
        chat_id INTEGER PRIMARY KEY, title TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        body TEXT NOT NULL,
        due INTEGER NOT NULL,
        repeat INTEGER NOT NULL,
        retry_at INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'active',
        error TEXT,
        claimed_at INTEGER
    );
    CREATE INDEX IF NOT EXISTS schedules_due ON schedules(state, due);
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path) as conn:
            await conn.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)
            columns = await conn.execute_fetchall("PRAGMA table_info(schedules)")
            if not any(column[1] == "claimed_at" for column in columns):
                await conn.execute("ALTER TABLE schedules ADD COLUMN claimed_at INTEGER")
            await conn.execute(
                "UPDATE schedules SET state='paused', error='Interrupted delivery. Check the group before resuming.' "
                "WHERE state='sending'",
            )
            await conn.commit()

    async def execute(self, sql: str, *params: object) -> int:
        async with aiosqlite.connect(self.path) as conn:
            async with conn.execute(sql, params) as cursor:
                changed = cursor.rowcount
            await conn.commit()
            return changed

    async def rows(self, sql: str, *params: object) -> list[aiosqlite.Row]:
        async with aiosqlite.connect(self.path) as conn:
            conn.row_factory = aiosqlite.Row
            return list(await conn.execute_fetchall(sql, params))

    async def save_group(self, chat_id: int, title: str) -> None:
        await self.execute(
            "INSERT INTO scheduler_targets VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title",
            chat_id, title,
        )

    async def remove_group(self, chat_id: int) -> None:
        async with aiosqlite.connect(self.path) as conn:
            await conn.execute("DELETE FROM scheduler_targets WHERE chat_id=?", (chat_id,))
            await conn.execute(
                "UPDATE schedules SET state='paused', error='Group disabled' "
                "WHERE chat_id=? AND state IN ('active','sending')", (chat_id,),
            )
            await conn.commit()

    async def add_schedule(self, owner: int, chat_id: int, body: str, due: int, repeat: int) -> int | None:
        async with aiosqlite.connect(self.path) as conn:
            async with conn.execute(
                "INSERT INTO schedules(owner, chat_id, body, due, repeat) "
                "SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM scheduler_targets WHERE chat_id=?) "
                "RETURNING id",
                (owner, chat_id, body, due, repeat, chat_id),
            ) as cursor:
                row = await cursor.fetchone()
            await conn.commit()
            return row[0] if row else None

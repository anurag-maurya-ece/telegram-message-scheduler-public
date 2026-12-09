"""Copy local scheduler data into a fresh PostgreSQL database before switching hosts."""

import asyncio
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import asyncpg
from dotenv import load_dotenv

from bot.postgres import PostgresDatabase, select_scheduler_schema


async def migrate() -> None:
    load_dotenv()
    source = Path(os.getenv("DB_PATH", "data/bot.sqlite3")).resolve()
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit("Set DATABASE_URL to your destination PostgreSQL URI.")
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as local:
        local.execute("BEGIN")
        groups = local.execute("SELECT chat_id,title FROM scheduler_targets").fetchall()
        jobs = local.execute(
            "SELECT id,owner,chat_id,body,due,repeat,retry_at,state,error FROM schedules ORDER BY id",
        ).fetchall()
    if any(job[7] == "sending" for job in jobs):
        raise SystemExit("A local delivery was interrupted. Check its state locally before migrating.")

    async with asyncpg.create_pool(
        dsn, min_size=0, max_size=1, timeout=15, command_timeout=15, setup=select_scheduler_schema,
    ) as pool:
        await PostgresDatabase(pool).initialize()
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("LOCK TABLE scheduler_targets, schedules IN EXCLUSIVE MODE")
            if await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM scheduler_targets) OR EXISTS(SELECT 1 FROM schedules)",
            ):
                raise SystemExit("Destination already has scheduler data. Use a fresh database.")
            await conn.executemany("INSERT INTO scheduler_targets VALUES ($1,$2)", groups)
            await conn.executemany(
                "INSERT INTO schedules(id,owner,chat_id,body,due,repeat,retry_at,state,error) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)", jobs,
            )
            await conn.execute(
                "SELECT setval(pg_get_serial_sequence('schedules','id'), "
                "COALESCE(MAX(id),1), COUNT(*)>0) FROM schedules",
            )
    print(f"Migrated {len(groups)} group(s) and {len(jobs)} schedule(s).")


if __name__ == "__main__":
    try:
        asyncio.run(migrate())
    except Exception as exc:
        raise SystemExit(f"Migration failed ({type(exc).__name__}). Check the database connection and permissions.") from None

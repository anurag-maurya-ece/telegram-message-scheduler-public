import asyncio
import logging
import signal
from contextlib import AsyncExitStack

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation

from bot.config import Config
from bot.db import Database
from bot.handlers.admin import admin_router
from bot.handlers.groups import group_router
from bot.postgres import PostgresDatabase, select_scheduler_schema
from bot.services.scheduler import Scheduler
from bot.webhook import serve


async def main() -> None:
    config = Config.from_env()
    async with AsyncExitStack() as stack:
        if config.database_url:
            pool = await stack.enter_async_context(asyncpg.create_pool(
                config.database_url, min_size=0, max_size=4, timeout=15,
                command_timeout=15, setup=select_scheduler_schema,
            ))
            db = PostgresDatabase(pool)
        else:
            db = Database(config.db_path)
        await run(config, db)


async def run(config: Config, db: Database) -> None:
    await db.initialize()
    admin_params = ",".join("?" for _ in config.admins)
    await db.execute(
        "UPDATE schedules SET state='paused', error='Owner is no longer an admin' "
        f"WHERE state='active' AND owner NOT IN ({admin_params})",
        *config.admins,
    )
    async with Bot(config.bot_token) as bot:
        dispatcher = Dispatcher(db=db, events_isolation=SimpleEventIsolation())
        dispatcher.include_routers(group_router(config.admins), admin_router(config.admins))
        scheduler = Scheduler(bot, db)
        if config.public_url:
            server = asyncio.create_task(serve(bot, dispatcher, scheduler, config))
            loop = asyncio.get_running_loop()
            try:
                loop.add_signal_handler(signal.SIGTERM, server.cancel)
            except NotImplementedError:
                pass
            try:
                await server
            except asyncio.CancelledError:
                pass
            return
        await bot.delete_webhook(drop_pending_updates=False)
        account = await bot.me()
        logging.getLogger(__name__).info("Starting scheduler polling for @%s", account.username)
        worker = asyncio.create_task(scheduler.run())
        try:
            await dispatcher.start_polling(bot, close_bot_session=False, handle_as_tasks=False)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("aiogram").setLevel(logging.CRITICAL)
    try:
        asyncio.run(main())
    except Exception as exc:
        logging.getLogger(__name__).error("Bot stopped (%s). Check configuration and connectivity.", type(exc).__name__)
        raise SystemExit(1) from None

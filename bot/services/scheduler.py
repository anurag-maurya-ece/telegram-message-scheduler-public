import asyncio
import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import LinkPreviewOptions

from bot.db import Database
from bot.schedule import next_occurrence

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, bot: Bot, db: Database) -> None:
        self.bot = bot
        self.db = db

    async def run(self) -> None:
        while True:
            try:
                await self.send_due()
            except Exception as exc:
                log.error("Scheduler loop failed (%s)", type(exc).__name__)
            await asyncio.sleep(2)

    async def send_due(self) -> None:
        now = int(time.time())
        await self.db.execute(
            "UPDATE schedules SET state='paused', error='Interrupted delivery. Check the group before resuming.' "
            "WHERE state='sending' AND (claimed_at IS NULL OR claimed_at <= ?)", now - 600,
        )
        jobs = await self.db.rows(
            "SELECT * FROM schedules WHERE state='active' AND due<=? AND retry_at<=? "
            "ORDER BY due, id LIMIT 25", now, now,
        )
        for job in jobs:
            claimed = await self.db.execute(
                "UPDATE schedules SET state='sending', claimed_at=? "
                "WHERE id=? AND state='active' AND due=? AND retry_at<=? "
                "AND EXISTS (SELECT 1 FROM scheduler_targets WHERE chat_id=schedules.chat_id)",
                int(time.time()), job["id"], job["due"], now,
            )
            if not claimed:
                continue
            try:
                await self.bot.send_message(
                    job["chat_id"], job["body"],
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            except TelegramRetryAfter as exc:
                await self.db.execute(
                    "UPDATE schedules SET state='active', retry_at=? WHERE id=? AND state='sending'",
                    int(time.time()) + max(1, exc.retry_after), job["id"],
                )
                await asyncio.sleep(max(1, exc.retry_after))
            except TelegramAPIError as exc:
                await self.db.execute(
                    "UPDATE schedules SET state='paused', error=? WHERE id=? AND state='sending'",
                    type(exc).__name__, job["id"],
                )
                log.warning("Schedule %s paused (%s)", job["id"], type(exc).__name__)
                try:
                    await self.bot.send_message(
                        job["owner"], f"Schedule #{job['id']} paused after a delivery error. "
                        "Check group permissions and use /schedules to review it.",
                    )
                except TelegramAPIError:
                    log.info("Could not notify schedule owner")
            else:
                due, repeat = job["due"], job["repeat"]
                await self.db.execute(
                    "UPDATE schedules SET state=CASE WHEN repeat>0 AND state='paused' "
                    "THEN 'paused' ELSE ? END, due=?, retry_at=0, "
                    "error=CASE WHEN repeat>0 AND state='paused' THEN error ELSE NULL END "
                    "WHERE id=? AND (state='sending' OR (state='paused' AND error='Group disabled'))",
                    "active" if repeat else "sent",
                    next_occurrence(due, repeat, int(time.time())) if repeat else due,
                    job["id"],
                )
            await asyncio.sleep(1)

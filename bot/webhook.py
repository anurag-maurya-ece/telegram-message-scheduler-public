import asyncio
import hashlib
import hmac
import logging

from aiohttp import web
from aiogram import Bot, Dispatcher

from bot.config import Config
from bot.services.scheduler import Scheduler

log = logging.getLogger(__name__)


def make_app(bot: Bot, dispatcher: Dispatcher, scheduler: Scheduler, config: Config) -> web.Application:
    app = web.Application(client_max_size=1024 * 1024)
    telegram_secret = hashlib.sha256(config.webhook_secret.encode()).hexdigest()
    tick: asyncio.Task[None] | None = None

    async def health(request: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def webhook(request: web.Request) -> web.Response:
        secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "").encode()
        if not hmac.compare_digest(secret, telegram_secret.encode()):
            raise web.HTTPUnauthorized()
        update = await request.json()
        await dispatcher.feed_raw_update(bot, update)
        return web.Response(text="ok")

    async def deliver() -> None:
        try:
            await scheduler.send_due()
        except Exception as exc:
            log.error("Scheduler tick failed (%s)", type(exc).__name__)

    async def wake(request: web.Request) -> web.Response:
        nonlocal tick
        token = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(token, f"Bearer {config.scheduler_secret}".encode()):
            raise web.HTTPUnauthorized()
        if tick is None or tick.done():
            tick = asyncio.create_task(deliver())
        return web.Response(status=202, text="accepted")

    async def start(application: web.Application) -> None:
        await bot.set_webhook(
            f"{config.public_url}/telegram", secret_token=telegram_secret,
            allowed_updates=dispatcher.resolve_used_update_types(), max_connections=1,
        )
        log.info("Telegram webhook configured")

    async def stop(application: web.Application) -> None:
        if tick and not tick.done():
            tick.cancel()
            await asyncio.gather(tick, return_exceptions=True)
        await dispatcher.storage.close()
        await dispatcher.fsm.events_isolation.close()

    app.router.add_get("/health", health)
    app.router.add_post("/telegram", webhook)
    app.router.add_post("/tasks/tick", wake)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
    return app


async def serve(bot: Bot, dispatcher: Dispatcher, scheduler: Scheduler, config: Config) -> None:
    runner = web.AppRunner(make_app(bot, dispatcher, scheduler, config), access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", config.port).start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()

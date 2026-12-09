import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    bot_token: str = field(repr=False)
    admins: frozenset[int]
    db_path: Path
    database_url: str = field(default="", repr=False)
    public_url: str = ""
    webhook_secret: str = field(default="", repr=False)
    scheduler_secret: str = field(default="", repr=False)
    port: int = 10000

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        admins = frozenset(int(value) for value in os.getenv("ADMIN_IDS", "").replace(",", " ").split())
        if not token or not admins or min(admins) <= 0:
            raise ValueError("Set BOT_TOKEN and positive Telegram IDs in ADMIN_IDS.")
        public_url = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL", "")).rstrip("/")
        database_url = os.getenv("DATABASE_URL", "").strip()
        webhook_secret = os.getenv("WEBHOOK_SECRET", "")
        scheduler_secret = os.getenv("SCHEDULER_SECRET", "")
        if os.getenv("RENDER") == "true" and not public_url:
            raise ValueError("Render deployment requires RENDER_EXTERNAL_URL or PUBLIC_URL.")
        if public_url:
            url = urlparse(public_url)
            if url.scheme != "https" or not url.netloc or url.path or url.query or url.fragment:
                raise ValueError("PUBLIC_URL must be an HTTPS origin with no path.")
            if not database_url:
                raise ValueError("Webhook mode requires a persistent DATABASE_URL.")
            if not all(re.fullmatch(r"[A-Za-z0-9_+/=-]{24,256}", secret)
                       for secret in (webhook_secret, scheduler_secret)):
                raise ValueError("Set WEBHOOK_SECRET and SCHEDULER_SECRET to separate strong random values.")
            if webhook_secret == scheduler_secret:
                raise ValueError("Webhook and scheduler secrets must differ.")
        return cls(
            token, admins, Path(os.getenv("DB_PATH", "data/bot.sqlite3")), database_url,
            public_url, webhook_secret, scheduler_secret, int(os.getenv("PORT", "10000")),
        )

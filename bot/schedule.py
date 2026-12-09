import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Timing:
    due: int
    interval: int


def parse_timing(value: str, now: datetime) -> Timing:
    value = value.strip().lower()
    if match := re.fullmatch(r"every ([1-9][0-9]{0,3})([mhd])", value):
        number, unit = match.groups()
        interval = int(number) * {"m": 60, "h": 3600, "d": 86400}[unit]
        if not 900 <= interval <= 366 * 86400:
            raise ValueError("Repeat intervals must be between 15 minutes and 366 days.")
        return Timing(math.ceil(now.timestamp()) + interval, interval)
    if match := re.fullmatch(r"daily (\d{2}):(\d{2})", value):
        hour, minute = map(int, match.groups())
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
        return Timing(int(due.timestamp()), 86400)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", value):
        raise ValueError("Use YYYY-MM-DD HH:MM, daily HH:MM, or every 2h.")
    due = datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    if not now < due <= now + timedelta(days=366):
        raise ValueError("Pick a future time within the next 366 days.")
    return Timing(int(due.timestamp()), 0)


def next_occurrence(due: int, interval: int, now: int) -> int:
    return due + max(1, (now - due) // interval + 1) * interval


def show_time(timestamp: int, zone: ZoneInfo) -> str:
    return datetime.fromtimestamp(timestamp, zone).strftime("%d %b %Y, %H:%M %Z")


def show_repeat(interval: int) -> str:
    if not interval:
        return "Once"
    if interval % 86400 == 0:
        return f"Every {interval // 86400} day(s)"
    if interval % 3600 == 0:
        return f"Every {interval // 3600} hour(s)"
    return f"Every {interval // 60} minute(s)"

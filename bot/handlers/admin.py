import time
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import LinkPreviewOptions, Message

from bot.db import Database
from bot.schedule import parse_timing, show_repeat, show_time

IST = ZoneInfo("Asia/Kolkata")
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


class Draft(StatesGroup):
    group = State()
    body = State()
    timing = State()
    confirm = State()


async def send_lines(message: Message, lines: list[str]) -> None:
    batch = ""
    for line in lines:
        if len(batch) + len(line) > 1800:
            await message.answer(batch.rstrip(), link_preview_options=NO_PREVIEW)
            batch = ""
        batch += line + "\n"
    if batch:
        await message.answer(batch.rstrip(), link_preview_options=NO_PREVIEW)


def admin_router(admin_ids: frozenset[int]) -> Router:
    router = Router()
    router.message.filter(F.chat.type == "private", F.from_user.id.in_(admin_ids))

    @router.message(Command("start", "help"))
    async def help_menu(message: Message) -> None:
        await message.answer(
            "Schedule Telegram messages (all times in IST).\n\n"
            "First, add me to a group and run /enable_schedule there as a group admin.\n\n"
            "/new · Create a schedule\n/schedules · View your schedules\n"
            "/pause <id> · Pause\n/resume <id> · Resume\n/delete <id> · Delete\n"
            "/cancel · Discard the current draft"
        )

    @router.message(Command("cancel"))
    async def cancel(message: Message, state: FSMContext) -> None:
        active = await state.get_state()
        await state.clear()
        await message.answer("Draft discarded." if active else "No draft is open.")

    @router.message(Command("new"))
    async def new(message: Message, state: FSMContext, db: Database) -> None:
        groups = await db.rows("SELECT * FROM scheduler_targets ORDER BY title, chat_id")
        if not groups:
            await message.answer("No groups enabled. Run /enable_schedule in your target group first.")
            return
        await state.set_data({"groups": [group["chat_id"] for group in groups]})
        await state.set_state(Draft.group)
        await send_lines(message, ["Step 1 of 3 · Reply with the group number", *(
            f"{number}. {group['title']}" for number, group in enumerate(groups, 1)
        )])

    @router.message(Command("schedules"))
    async def schedules(message: Message, db: Database) -> None:
        rows = await db.rows(
            "SELECT s.*, t.title FROM schedules s LEFT JOIN scheduler_targets t ON t.chat_id=s.chat_id "
            "WHERE s.owner=? ORDER BY s.state IN ('active','paused','sending') DESC, s.id DESC",
            message.from_user.id,
        )
        await send_lines(message, [
            f"#{row['id']} · {row['state']} · {row['title'] or row['chat_id']}\n"
            f"{show_repeat(row['repeat'])} · {show_time(row['due'], IST)}\n"
            f"{row['body'][:90]}" + (" · " + row["error"] if row["error"] else "")
            for row in rows
        ] or ["No schedules yet. Use /new."])

    @router.message(Command("pause", "resume", "delete"))
    async def manage(message: Message, command: CommandObject, db: Database) -> None:
        value = (command.args or "").strip()
        if not value.isascii() or not value.isdigit() or len(value) > 18:
            await message.answer(f"Use /{command.command} <id>. See /schedules for IDs.")
            return
        schedule_id = int(value)
        owner = message.from_user.id
        if command.command.lower() == "pause":
            changed = await db.execute(
                "UPDATE schedules SET state='paused' WHERE id=? AND owner=? AND state='active'",
                schedule_id, owner,
            )
        elif command.command.lower() == "resume":
            changed = await db.execute(
                "UPDATE schedules SET state='active', retry_at=0, error=NULL "
                "WHERE id=? AND owner=? AND state='paused' "
                "AND EXISTS (SELECT 1 FROM scheduler_targets WHERE chat_id=schedules.chat_id)",
                schedule_id, owner,
            )
        else:
            changed = await db.execute(
                "DELETE FROM schedules WHERE id=? AND owner=? AND state!='sending'", schedule_id, owner,
            )
        await message.answer(
            f"Schedule #{schedule_id} updated." if changed
            else "Schedule unavailable for that action. Check /schedules and group enrollment."
        )

    @router.message(Command("confirm"), Draft.confirm)
    async def confirm(message: Message, state: FSMContext, db: Database) -> None:
        data = await state.get_data()
        due = data["due"]
        if due <= time.time():
            await state.set_state(Draft.timing)
            await message.answer("That time has passed. Enter a new time or repeat interval.")
            return
        schedule_id = await db.add_schedule(
            message.from_user.id, data["chat_id"], data["body"], due, data["interval"],
        )
        await state.clear()
        if schedule_id is None:
            await message.answer("This group is no longer enabled. Use /new to pick another group.")
        else:
            await message.answer(f"Schedule #{schedule_id} saved. Use /schedules to manage it.")

    @router.message(Draft.group, F.text)
    async def choose_group(message: Message, state: FSMContext, db: Database) -> None:
        value = message.text.strip()
        groups = (await state.get_data())["groups"]
        if not value.isascii() or not value.isdigit() or len(value) > 9 or not 1 <= int(value) <= len(groups):
            await message.answer("Reply with a group number from the list, or use /cancel.")
            return
        rows = await db.rows("SELECT * FROM scheduler_targets WHERE chat_id=?", groups[int(value) - 1])
        if not rows:
            await message.answer("That group is unavailable. Pick an enabled group or use /new.")
            return
        await state.update_data(chat_id=rows[0]["chat_id"], title=rows[0]["title"])
        await state.set_state(Draft.body)
        await message.answer("Step 2 of 3 · Send the text you want me to post (up to 1,500 characters).")

    @router.message(Draft.body, F.text)
    async def body(message: Message, state: FSMContext) -> None:
        if not message.text.strip() or len(message.text.encode("utf-16-le")) // 2 > 1500:
            await message.answer("Send between 1 and 1,500 characters.")
            return
        await state.update_data(body=message.text)
        await state.set_state(Draft.timing)
        await message.answer(
            "Step 3 of 3 · When should I post it? Times are in IST.\n\n"
            "Once · YYYY-MM-DD HH:MM\nDaily · daily 09:00\nRepeat · every 2h or every 30m"
        )

    @router.message(Draft.timing, F.text)
    async def timing(message: Message, state: FSMContext) -> None:
        try:
            schedule = parse_timing(message.text, datetime.now(IST))
        except ValueError as exc:
            await message.answer(f"Invalid schedule. {exc}")
            return
        draft = await state.update_data(due=schedule.due, interval=schedule.interval)
        await state.set_state(Draft.confirm)
        await message.answer(
            f"{draft['title']}\n{show_time(schedule.due, IST)} · {show_repeat(schedule.interval)}\n\n"
            f"{draft['body']}\n\n/confirm to save · /cancel to discard",
            link_preview_options=NO_PREVIEW,
        )

    @router.message(Draft.confirm)
    async def awaiting_confirmation(message: Message) -> None:
        await message.answer("Use /confirm to save, /new to start again, or /cancel to discard.")

    @router.message(StateFilter(Draft.group, Draft.body, Draft.timing))
    async def needs_text(message: Message) -> None:
        await message.answer("This step needs a text reply. Use /cancel to stop.")

    return router

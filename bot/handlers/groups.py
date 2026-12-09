from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import ChatMemberUpdated, Message

from bot.db import Database


def group_router(admin_ids: frozenset[int]) -> Router:
    router = Router()
    group_chat = F.chat.type.in_({"group", "supergroup"})
    router.message.filter(group_chat)

    @router.message(Command("enable_schedule", "disable_schedule"), F.from_user.id.in_(admin_ids))
    async def configure(message: Message, db: Database, bot: Bot) -> None:
        try:
            member = await bot.get_chat_member(message.chat.id, message.from_user.id)
        except TelegramAPIError:
            await message.reply("Make the bot a group admin so it can verify your group permissions.")
            return
        if member.status not in {"administrator", "creator"}:
            return
        command = (message.text or "").split()[0].split("@")[0].lower()
        if command == "/enable_schedule":
            await db.save_group(message.chat.id, message.chat.title or str(message.chat.id))
            await message.reply("Scheduling enabled. Open my private chat and use /new.")
        else:
            await db.remove_group(message.chat.id)
            await message.reply("Scheduling disabled. Existing schedules for this group are paused.")

    @router.my_chat_member(group_chat)
    async def membership(update: ChatMemberUpdated, db: Database) -> None:
        member = update.new_chat_member
        if member.status in {"left", "kicked"} or (
            member.status == "restricted" and not member.is_member
        ):
            await db.remove_group(update.chat.id)

    @router.message(F.new_chat_title)
    async def rename(message: Message, db: Database) -> None:
        await db.execute(
            "UPDATE scheduler_targets SET title=? WHERE chat_id=?", message.new_chat_title, message.chat.id,
        )

    return router

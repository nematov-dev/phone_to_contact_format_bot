import asyncio
import logging
import os
import re

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import Message

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
USERBOT_ID = int(os.environ.get("USERBOT_ID", "0"))  # Userbot akkauntning raqamli Telegram ID si

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("bot")

router = Router()
PHONE_REGEX = re.compile(r"^\+?\d{7,15}$")

# requester_id -> message obyekti (javob qaytarish uchun)
pending_requests: dict[int, Message] = {}


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Salom! Telefon raqam yuboring (masalan: <code>+998999666676</code>)."
    )


# 1) Userbot kontaktni botga yuborganda ishlaydi
@router.message(F.from_user.id == USERBOT_ID, F.contact)
async def on_contact_from_userbot(message: Message, bot: Bot) -> None:
    caption = message.caption or ""
    parts = caption.split("|")
    requester_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None

    c = message.contact
    if not c:
        return

    if requester_id and requester_id in pending_requests:
        orig_msg = pending_requests.pop(requester_id)
        try:
            await bot.send_contact(
                chat_id=requester_id,
                phone_number=c.phone_number,
                first_name=c.first_name or "Contact",
                last_name=c.last_name or None,
                user_id=c.user_id,
                reply_to_message_id=orig_msg.message_id,
            )
            return
        except Exception as err:
            logger.warning(f"Foydalanuvchiga kontakt yuborishda xato: {err}")

    if requester_id:
        await bot.send_contact(
            chat_id=requester_id,
            phone_number=c.phone_number,
            first_name=c.first_name or "Contact",
            last_name=c.last_name or None,
            user_id=c.user_id,
        )


# 2) Userbot "topilmadi" deb javob berganda ishlaydi
@router.message(F.from_user.id == USERBOT_ID, F.text.startswith("LOOKUP_RESULT|"))
async def on_result_from_userbot(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split("|", 3)
    requester_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    status = parts[2] if len(parts) > 2 else ""

    if requester_id:
        pending_requests.pop(requester_id, None)
        if status == "not_found":
            await bot.send_message(requester_id, "❌ Bu raqamda Telegram topilmadi yoki kontakt yopiq.")


# 3) Oddiy foydalanuvchidan telefon raqam kelganda ishlaydi
@router.message(F.text)
async def on_phone_message(message: Message, bot: Bot) -> None:
    if not USERBOT_ID:
        await message.reply("⚠️ USERBOT_ID sozlanmagan.")
        return

    raw = (message.text or "").strip().replace(" ", "").replace("-", "")
    if not PHONE_REGEX.match(raw):
        await message.reply("Iltimos, to'g'ri telefon raqam yuboring. Masalan: <code>+998999666676</code>")
        return

    normalized = raw if raw.startswith("+") else "+" + raw
    if message.from_user:
        pending_requests[message.from_user.id] = message

    await message.reply("🔎 Tekshirilmoqda...")
    await bot.send_message(USERBOT_ID, f"LOOKUP_REQ|{message.from_user.id}|{normalized}")


async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN muhit o'zgaruvchisini kiriting.")
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)
    logger.info("Bot ishga tushdi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
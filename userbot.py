import asyncio
import logging
import os
import re
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.functions.contacts import ImportContactsRequest
from telethon.tl.types import InputMediaContact, InputPhoneContact

from config import API_HASH, API_ID

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("userbot")

SESSION_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "my_userbot")
client = TelegramClient(SESSION_PATH, API_ID, API_HASH)

FORMAT_HELP_TEXT = (
    "❌ Raqam noto'g'ri formatda yozildi.\n\n"
    "Iltimos, shu tartibda yozing:\n"
    "• <code>+998976560026</code>\n"
    "• <code>998976560026</code>\n"
    "• <code>976560026</code>\n"
    "• <code>97 656 00 26</code>"
)


def parse_phone(raw_text: str) -> tuple[str | None, bool]:
    """
    Qaytaradi: (normalized_phone, is_phone_attempt)
    - ('+998976560026', True) -> to'g'ri raqam
    - (None, True) -> raqam yozmoqchi bo'lgan, lekin xato yozgan
    - (None, False) -> oddiy matn (raqamga urinish emas)
    """
    text = raw_text.strip()
    if not text or len(text) > 35:
        return None, False

    # Oddiy gap yoki harflar aralashgan matnni o'tkazib yuborish
    if re.search(r"[a-zA-Zа-яА-ЯўқғҳЎҚҒҲ]", text):
        return None, False

    if not re.fullmatch(r"[\d\s\+\-\(\)\.]+", text):
        return None, False

    digits = re.sub(r"\D", "", text)
    if len(digits) < 5:
        return None, False

    # 9 xonali mahalliy format -> +998XXXXXXXXX
    if len(digits) == 9:
        return f"+998{digits}", True

    # 12 xonali 998... format -> +998XXXXXXXXX
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}", True

    # + bilan boshlangan boshqa xalqaro raqamlar (10-15 raqam)
    if text.startswith("+") and 10 <= len(digits) <= 15 and not digits.startswith("998"):
        return f"+{digits}", True

    # Raqamga o'xshaydi, lekin formati yoki uzunligi xato
    return None, True


async def save_to_contacts(phone: str) -> tuple[str, str]:
    """Raqamni akkaunt kontaktiga saqlaydi va (first_name, last_name) qaytaradi."""
    first_name = phone
    last_name = ""

    contact = InputPhoneContact(
        client_id=0,
        phone=phone,
        first_name=first_name,
        last_name=last_name,
    )
    result = await client(ImportContactsRequest([contact]))

    if result.users:
        tg_user = result.users[0]
        first_name = (getattr(tg_user, "first_name", None) or "").strip() or phone
        last_name = (getattr(tg_user, "last_name", None) or "").strip()

    return first_name, last_name


@client.on(events.NewMessage(func=lambda e: e.is_private))
async def on_private_message(event: events.NewMessage.Event) -> None:
    sender = await event.get_sender()
    if getattr(sender, "bot", False):
        return

    # Media xabarlarni (kontakt, rasm, fayl va h.k.) qaytadan ishlamaslik
    if event.message.media:
        return

    raw_text = (event.raw_text or "").strip()
    normalized_phone, is_phone_attempt = parse_phone(raw_text)

    if not is_phone_attempt:
        return

    if normalized_phone is None:
        await event.reply(FORMAT_HELP_TEXT, parse_mode="html")
        return

    try:
        # 1. Kontaktga saqlash
        first_name, last_name = await save_to_contacts(normalized_phone)

        # 2. Yozgan odamga kontakt ulashish qilib yuborish
        contact_media = InputMediaContact(
            phone_number=normalized_phone,
            first_name=first_name,
            last_name=last_name,
            vcard="",
        )
        await client.send_file(
            entity=event.chat_id,
            file=contact_media,
            reply_to=event.id,
        )
        logger.info(f"Saqlandi va yuborildi: {normalized_phone} -> chat={event.chat_id}")

    except FloodWaitError as fw:
        logger.warning(f"FloodWait: {fw.seconds}s")
        await event.reply(f"⏳ Telegram cheklovi: {fw.seconds} soniyadan keyin urinib ko'ring.")
    except Exception as e:
        logger.exception(f"Xatolik ({normalized_phone})")
        await event.reply(f"⚠️ Xatolik yuz berdi: {e}")


async def main() -> None:
    await client.start()
    me = await client.get_me()
    logger.info(f"Userbot ishga tushdi: {me.first_name} (@{me.username})")
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
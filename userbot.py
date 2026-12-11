import asyncio
import logging
import os
import re
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.functions.contacts import DeleteContactsRequest, ImportContactsRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputMediaContact, InputPeerUser, InputPhoneContact

from config import API_HASH, API_ID

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("userbot")

SESSION_PATH = os.path.join(os.path.dirname(__file__), "my_userbot")
client = TelegramClient(SESSION_PATH, API_ID, API_HASH)

FORMAT_HELP_TEXT = (
    "❌ Telefon raqam formati noto'g'ri kiritildi.\n\n"
    "Iltimos, raqamni quyidagi ko'rinishlardan birida yuboring:\n"
    "• <code>+998976560026</code>\n"
    "• <code>998976560026</code>\n"
    "• <code>976560026</code>\n"
    "• <code>97 656 00 26</code>"
)


def parse_uz_phone(raw_text: str) -> tuple[str | None, bool]:
    """
    Qaytaradi: (normalized_phone, looks_like_phone_attempt)
    - Agar to'g'ri raqam bo'lsa: ('+998976560026', True)
    - Agar raqam yozmoqchi bo'lgan-u xato yozgan bo'lsa: (None, True)
    - Agar oddiy suhbat matni bo'lsa: (None, False)
    """
    text = raw_text.strip()
    if not text or len(text) > 35:
        return None, False

    # Matnda harflar ko'p bo'lsa, bu oddiy xabar (masalan: "salom 2 ta non ol")
    if re.search(r"[a-zA-Zа-яА-ЯўқғҳЎҚҒҲ]", text):
        return None, False

    # Faqat raqam va telefon belgilaridan iboratligini tekshiramiz
    if not re.fullmatch(r"[\d\s\+\-\(\)\.]+", text):
        return None, False

    digits = re.sub(r"\D", "", text)
    if len(digits) < 5:
        return None, False

    # 9 xonali mahalliy format: 976560026 -> +998976560026
    if len(digits) == 9:
        return f"+998{digits}", True

    # 12 xonali xalqaro UZ format: 998976560026 -> +998976560026
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}", True

    # Boshqa xalqaro raqamlar (+ bilan boshlangan 10-15 xonali)
    if text.startswith("+") and 10 <= len(digits) <= 15 and not digits.startswith("998"):
        return f"+{digits}", True

    # Raqamga o'xshaydi, lekin uzunligi yoki kodi noto'g'ri (masalan: 97656002 yoki +9989765600265)
    return None, True


async def resolve_contact_info(phone: str) -> dict:
    """Raqamni vaqtincha kontaktga qo'shib, Telegram profilini aniqlaydi va kontaktlardan o'chiradi."""
    contact_input = InputPhoneContact(
        client_id=0,
        phone=phone,
        first_name=phone,
        last_name="",
    )
    result = await client(ImportContactsRequest([contact_input]))
    await asyncio.sleep(0.8)

    if not result.users:
        return {
            "found": False,
            "phone": phone,
            "first_name": phone,
            "last_name": "",
            "username": None,
            "user_id": None,
        }

    tg_user = result.users[0]
    user_id = getattr(tg_user, "id", None)
    access_hash = getattr(tg_user, "access_hash", None)

    profile_user = tg_user
    if user_id is not None and access_hash is not None:
        try:
            users_resp = await client(
                GetUsersRequest(id=[InputPeerUser(user_id=user_id, access_hash=access_hash)])
            )
            if users_resp:
                profile_user = users_resp[0]
        except Exception as e:
            logger.warning(f"GetUsersRequest xatosi ({phone}): {e}")

    first_name = (getattr(profile_user, "first_name", None) or "").strip() or phone
    last_name = (getattr(profile_user, "last_name", None) or "").strip()
    username = getattr(profile_user, "username", None) or getattr(tg_user, "username", None)
    real_phone = getattr(profile_user, "phone", None) or getattr(tg_user, "phone", None) or phone
    real_phone = "+" + str(real_phone).lstrip("+")

    # Kontaktlar ro'yxati toza qolishi uchun darhol o'chiramiz
    try:
        if user_id is not None and access_hash is not None:
            await client(DeleteContactsRequest(id=[InputPeerUser(user_id=user_id, access_hash=access_hash)]))
        else:
            await client(DeleteContactsRequest(id=[tg_user]))
    except Exception as del_err:
        logger.warning(f"Kontaktni o'chirishda xato ({phone}): {del_err}")

    return {
        "found": True,
        "phone": real_phone,
        "first_name": first_name,
        "last_name": last_name,
        "username": username,
        "user_id": user_id,
    }


@client.on(events.NewMessage(func=lambda e: e.is_private))
async def on_private_message(event: events.NewMessage.Event) -> None:
    # Boshqa botlardan kelgan xabarlarga javob bermaslik
    sender = await event.get_sender()
    if getattr(sender, "bot", False):
        return

    # O'zimiz yuborgan kontakt kartochkalarini qayta ishlamaslik
    if event.message.media:
        return

    raw_text = event.raw_text or ""
    normalized_phone, is_phone_attempt = parse_uz_phone(raw_text)

    if not is_phone_attempt:
        return

    if normalized_phone is None:
        await event.reply(FORMAT_HELP_TEXT, parse_mode="html")
        return

    logger.info(f"So'rov qabul qilindi: chat_id={event.chat_id}, phone={normalized_phone}")

    try:
        info = await resolve_contact_info(normalized_phone)

        # Telegram Contact kartochkasi ko'rinishida yuborish
        contact_media = InputMediaContact(
            phone_number=info["phone"],
            first_name=info["first_name"],
            last_name=info["last_name"],
            vcard="",
        )
        await client.send_file(event.chat_id, contact_media, reply_to=event.id)

        if not info["found"]:
            await event.reply(
                f"ℹ️ <code>{info['phone']}</code> raqamida Telegram akkaunt topilmadi yoki maxfiylik sozlamalari yopiq.",
                parse_mode="html",
            )

    except FloodWaitError as fw:
        logger.warning(f"FloodWait: {fw.seconds} soniya")
        await event.reply(f"⏳ Telegram cheklovi (FloodWait). {fw.seconds} soniyadan keyin qayta urinib ko'ring.")
    except Exception as e:
        logger.exception(f"Xatolik ({normalized_phone})")
        await event.reply(f"⚠️ Xatolik yuz berdi: {e}")


async def main() -> None:
    await client.start()
    me = await client.get_me()
    logger.info(f"Userbot ishga tushdi: {me.first_name} (@{me.username}) | ID: {me.id}")
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
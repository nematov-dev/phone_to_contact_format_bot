import asyncio
import logging
import os
import re

from telethon import TelegramClient, events
from telethon.tl.functions.contacts import AddContactRequest, ImportContactsRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputMediaContact, InputPeerUser, InputPhoneContact

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("userbot_bridge")

API_ID = int(os.environ.get("API_ID", "0"))
API_HASH = os.environ.get("API_HASH", "")
SESSION_NAME = os.environ.get("SESSION_NAME", "sessions/acc_998332421229")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")  # Masalan: @my_lookup_bot

PHONE_REGEX = re.compile(r"^\+?\d{7,15}$")


async def save_contact_and_send_to_bot(
    client: TelegramClient,
    bot_entity,
    raw_phone: str,
    requester_id: int | None = None,
) -> None:
    phone_plus = raw_phone if raw_phone.startswith("+") else "+" + raw_phone

    contact_input = InputPhoneContact(
        client_id=0,
        phone=phone_plus,
        first_name="Contact",
        last_name="",
    )
    result = await client(ImportContactsRequest([contact_input]))
    await asyncio.sleep(1.0)

    if not result.users:
        await client.send_message(
            bot_entity,
            f"LOOKUP_RESULT|{requester_id or 0}|not_found|{phone_plus}",
        )
        return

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
        except Exception as err:
            logger.warning(f"GetUsersRequest xatosi: {err}")

    first_name = (getattr(profile_user, "first_name", None) or "").strip()
    last_name = (getattr(profile_user, "last_name", None) or "").strip()
    username = getattr(profile_user, "username", None) or getattr(tg_user, "username", None)
    real_phone = "+" + str(getattr(profile_user, "phone", None) or phone_plus).lstrip("+")

    display_first = first_name or (f"@{username}" if username else f"ID {user_id}")

    # Userbot o'z kontaktiga saqlaydi (DeleteContacts chaqirilmaydi!)
    if user_id is not None and access_hash is not None:
        try:
            await client(
                AddContactRequest(
                    id=InputPeerUser(user_id=user_id, access_hash=access_hash),
                    first_name=display_first,
                    last_name=last_name,
                    phone=real_phone,
                    add_phone_privacy_exception=True,
                )
            )
            logger.info(f"Kontakt userbot kontaktiga saqlandi: {real_phone} (id={user_id})")
        except Exception as add_err:
            logger.warning(f"AddContactRequest xatosi: {add_err}")

    # Kontakt kartochkasini botga yuboramiz
    media = InputMediaContact(
        phone_number=real_phone,
        first_name=display_first,
        last_name=last_name,
        vcard="",
    )
    await client.send_file(
        bot_entity,
        media,
        caption=f"LOOKUP_CONTACT|{requester_id or 0}|{user_id or ''}|{username or ''}",
    )


async def main() -> None:
    if not API_ID or not API_HASH or not BOT_USERNAME:
        raise RuntimeError("API_ID, API_HASH va BOT_USERNAME muhit o'zgaruvchilarini kiriting.")

    os.makedirs(os.path.dirname(SESSION_NAME) or ".", exist_ok=True)
    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
    await client.start()

    bot_entity = await client.get_entity(BOT_USERNAME)
    # Userbot botga /start bosib qo'yadi
    await client.send_message(bot_entity, "/start")
    logger.info(f"Userbot {BOT_USERNAME} ga /start yubordi va kutish rejimiga o'tdi.")

    @client.on(events.NewMessage(from_users=bot_entity.id))
    async def on_bot_request(event: events.NewMessage.Event) -> None:
        txt = (event.raw_text or "").strip()
        # Botdan keladigan format: LOOKUP_REQ|<requester_id>|<phone>
        if txt.startswith("LOOKUP_REQ|"):
            parts = txt.split("|", 2)
            if len(parts) == 3:
                req_id = int(parts[1]) if parts[1].isdigit() else None
                phone_val = parts[2].strip().replace(" ", "").replace("-", "")
                if PHONE_REGEX.match(phone_val):
                    await save_contact_and_send_to_bot(client, bot_entity, phone_val, req_id)

    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
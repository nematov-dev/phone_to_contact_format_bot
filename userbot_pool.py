import asyncio
import logging
import os
import re

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.functions.contacts import AddContactRequest, DeleteContactsRequest, ImportContactsRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputMediaContact, InputPeerUser, InputPhoneContact

from config import API_HASH, API_ID, DAILY_CHECK_LIMIT, SESSIONS_DIR
from database import increment_usage, list_accounts, mark_account_limit_full

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("userbot_pool")

PHONE_REGEX = re.compile(r"^\+?\d{7,15}$")


class UserbotPoolRunner:
    def __init__(self) -> None:
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        self.clients: dict[int, TelegramClient] = {}
        self.me_info: dict[int, dict] = {}
        self._lock = asyncio.Lock()

    def session_path(self, session_name: str) -> str:
        return os.path.join(SESSIONS_DIR, session_name)

    def get_active_fallback_account(self, exclude_id: int | None = None) -> dict | None:
        accounts = list_accounts()
        for acc in accounts:
            if acc["id"] == exclude_id:
                continue
            if acc["status"] == "active" and acc.get("daily_used", 0) < DAILY_CHECK_LIMIT:
                return acc
        return None

    async def send_active_account_contact(
        self,
        current_client: TelegramClient,
        current_acc: dict,
        target_peer,
    ) -> None:
        fallback_acc = self.get_active_fallback_account(exclude_id=current_acc["id"])
        if not fallback_acc:
            await current_client.send_message(
                target_peer,
                "⚠️ Bu akkauntda limit to'ldi. Hozircha boshqa faol akkaunt topilmadi.",
            )
            return

        fb_info = self.me_info.get(fallback_acc["id"]) or {}
        fb_username = fb_info.get("username")
        fb_phone = "+" + str(fallback_acc["phone"]).lstrip("+")
        fb_first = fb_info.get("first_name") or f"Faol #{fallback_acc['id']}"
        fb_last = fb_info.get("last_name") or ""

        # Faol akkaunt kontaktini foydalanuvchiga yuborish
        media = InputMediaContact(
            phone_number=fb_phone,
            first_name=fb_first,
            last_name=fb_last,
            vcard="",
        )
        await current_client.send_file(target_peer, media)

        hint = (
            f"⚠️ Bu akkauntda limit to'ldi.\n"
            f"✅ Faol akkauntga yozing: @{fb_username}"
            if fb_username
            else f"⚠️ Bu akkauntda limit to'ldi.\n✅ Faol akkaunt raqami: `{fb_phone}`"
        )
        await current_client.send_message(target_peer, hint)

    async def handle_lookup(self, acc: dict, client: TelegramClient, event: events.NewMessage.Event, raw_phone: str) -> None:
        acc_id = acc["id"]
        phone_plus = raw_phone if raw_phone.startswith("+") else "+" + raw_phone

        # Limit tugagan bo'lsa, faol akkauntni beramiz
        if acc.get("status") != "active" or acc.get("daily_used", 0) >= DAILY_CHECK_LIMIT:
            mark_account_limit_full(acc_id, wait_seconds=3600, reason="Kunlik limit to'lgan")
            await self.send_active_account_contact(client, acc, event.chat_id)
            return

        async with self._lock:
            try:
                contact_input = InputPhoneContact(
                    client_id=0,
                    phone=phone_plus,
                    first_name="Contact",
                    last_name="",
                )
                result = await client(ImportContactsRequest([contact_input]))
                increment_usage(acc_id)
                await asyncio.sleep(1.0)

                if not result.users:
                    await event.reply("❌ Bu raqamda Telegram topilmadi yoki kontakt yopiq.")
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
                    except Exception as u_err:
                        logger.warning(f"[Acc #{acc_id}] GetUsersRequest xatosi: {u_err}")

                first_name = (getattr(profile_user, "first_name", None) or "").strip()
                last_name = (getattr(profile_user, "last_name", None) or "").strip()
                username = getattr(profile_user, "username", None) or getattr(tg_user, "username", None)
                real_phone = "+" + str(getattr(profile_user, "phone", None) or phone_plus).lstrip("+")

                display_first = first_name or (f"@{username}" if username else f"ID {user_id}")

                if not username and user_id is not None and access_hash is not None:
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
                    except Exception as add_err:
                        logger.warning(f"[Acc #{acc_id}] AddContactRequest xatosi: {add_err}")

                media = InputMediaContact(
                    phone_number=real_phone,
                    first_name=display_first,
                    last_name=last_name,
                    vcard="",
                )
                await client.send_file(event.chat_id, media, reply_to=event.id)

                if username:
                    try:
                        if user_id is not None and access_hash is not None:
                            await client(
                                DeleteContactsRequest(id=[InputPeerUser(user_id=user_id, access_hash=access_hash)])
                            )
                    except Exception:
                        pass

            except FloodWaitError as fw:
                logger.warning(f"[Acc #{acc_id}] FloodWaitError: {fw.seconds}s")
                mark_account_limit_full(acc_id, wait_seconds=fw.seconds, reason=f"FloodWait: {fw.seconds}s")
                await self.send_active_account_contact(client, acc, event.chat_id)

            except Exception as exc:
                logger.exception(f"[Acc #{acc_id}] Xato: {exc}")
                await event.reply(f"⚠️ Tekshirishda xatolik: {exc}")

    async def start_all(self) -> None:
        if not API_ID or not API_HASH:
            raise RuntimeError("API_ID va API_HASH sozlanmagan.")

        accounts = [a for a in list_accounts() if a.get("session_name")]
        if not accounts:
            raise RuntimeError("Bazadan birorta ham session_name topilmadi.")

        for acc in accounts:
            acc_id = acc["id"]
            client = TelegramClient(self.session_path(acc["session_name"]), API_ID, API_HASH)
            await client.connect()
            if not await client.is_user_authorized():
                logger.warning(f"[Acc #{acc_id} {acc['phone']}] Avtorizatsiyadan o'tmagan, o'tkazib yuborildi.")
                await client.disconnect()
                continue

            me = await client.get_me()
            self.me_info[acc_id] = {
                "id": getattr(me, "id", None),
                "username": getattr(me, "username", None),
                "first_name": getattr(me, "first_name", None),
                "last_name": getattr(me, "last_name", None),
            }
            self.clients[acc_id] = client

            @client.on(events.NewMessage(incoming=True))
            async def on_msg(event: events.NewMessage.Event, _acc=acc, _cli=client) -> None:
                txt = (event.raw_text or "").strip().replace(" ", "").replace("-", "")
                if PHONE_REGEX.match(txt):
                    await self.handle_lookup(_acc, _cli, event, txt)

            logger.info(
                f"[Acc #{acc_id} {acc['phone']}] Ishga tushdi (@{self.me_info[acc_id].get('username')})."
            )

        if not self.clients:
            raise RuntimeError("Birorta ham faol userbot sessiya ulanmadi.")

        await asyncio.gather(*(c.run_until_disconnected() for c in self.clients.values()))


async def main() -> None:
    runner = UserbotPoolRunner()
    await runner.start_all()


if __name__ == "__main__":
    asyncio.run(main())
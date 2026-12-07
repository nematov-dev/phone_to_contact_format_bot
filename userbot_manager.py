import asyncio
import logging
import os
import time
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
    UserIsBlockedError,
    UserPrivacyRestrictedError,
)
from telethon.tl.functions.contacts import DeleteContactsRequest, ImportContactsRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputPeerUser, InputPhoneContact

from config import API_HASH, API_ID, SESSIONS_DIR
from database import (
    increment_usage,
    list_accounts,
    mark_account_disabled,
    mark_account_limit_full,
)

logger = logging.getLogger("userbot_manager")

_TEMP_NAMES = {"temp", "check", "contact", "telegram", "user", "telegram user"}
_LOOKUP_CACHE_TTL = 900  # 15 daqiqa


class UserbotManager:
    def __init__(self) -> None:
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        self._clients: dict[int, TelegramClient] = {}
        self._pending_logins: dict[int, dict] = {}
        self._lookup_targets: dict[str, dict] = {}
        self._lock = asyncio.Lock()
        self._rr_index = 0

    def _session_path(self, session_name: str) -> str:
        return os.path.join(SESSIONS_DIR, session_name)

    def _cleanup_expired_targets(self) -> None:
        now = time.time()
        expired = [k for k, v in self._lookup_targets.items() if now - v["created_at"] > _LOOKUP_CACHE_TTL]
        for k in expired:
            self._lookup_targets.pop(k, None)

    def store_lookup_target(self, acc_id: int, phone: str, user_id: int, access_hash: int) -> str:
        self._cleanup_expired_targets()
        key = f"{acc_id}:{user_id}:{int(time.time() * 1000) % 100000}"
        self._lookup_targets[key] = {
            "acc_id": acc_id,
            "phone": phone,
            "user_id": int(user_id),
            "access_hash": int(access_hash),
            "created_at": time.time(),
        }
        return key

    async def send_dm_via_userbot(self, target_key: str, text: str) -> tuple[bool, str]:
        self._cleanup_expired_targets()
        target = self._lookup_targets.get(target_key)
        if not target:
            return False, "So'rov vaqti tugagan. Raqamni qaytadan tekshiring."

        accounts = list_accounts()
        acc = next((a for a in accounts if a["id"] == target["acc_id"] and a["status"] == "active"), None)
        if not acc:
            acc = next((a for a in accounts if a["status"] == "active"), None)
        if not acc:
            return False, "Xabar yuborish uchun faol userbot akkaunt topilmadi."

        async with self._lock:
            try:
                client = await self.get_client(acc)
                peer = InputPeerUser(user_id=target["user_id"], access_hash=target["access_hash"])
                await client.send_message(peer, text)
                logger.info(
                    f"[DM] Acc #{acc['id']} ({acc['phone']}) -> user_id={target['user_id']} ga xabar yubordi."
                )
                return True, "Xabar userbot akkaunt orqali foydalanuvchiga yuborildi."
            except UserPrivacyRestrictedError:
                return False, "Foydalanuvchi maxfiylik sozlamalari sababli xabar qabul qilmaydi."
            except UserIsBlockedError:
                return False, "Foydalanuvchi userbotni bloklagan."
            except FloodWaitError as e:
                mark_account_limit_full(acc["id"], wait_seconds=e.seconds, reason=f"FloodWait DM: {e.seconds}s")
                return False, f"Vaqtinchalik limit ({e.seconds}s). Keyinroq urinib ko'ring."
            except Exception as e:
                logger.exception(f"[DM] Xabar yuborishda xato: {e}")
                return False, f"Xabar yuborishda xatolik: {e}"

    async def get_client(self, account: dict) -> TelegramClient:
        acc_id = account["id"]
        client = self._clients.get(acc_id)
        if client is None:
            sess_path = self._session_path(account["session_name"])
            logger.info(f"[Acc #{acc_id} {account['phone']}] Yangi TelegramClient ochilmoqda: {sess_path}")
            client = TelegramClient(sess_path, API_ID, API_HASH)
            self._clients[acc_id] = client

        if not client.is_connected():
            logger.info(f"[Acc #{acc_id} {account['phone']}] Telegramga ulanmoqda...")
            await client.connect()

        if not await client.is_user_authorized():
            logger.error(f"[Acc #{acc_id} {account['phone']}] Sessiya avtorizatsiyadan o'tmagan!")
            raise RuntimeError("Sessiya avtorizatsiyadan o'tmagan. Qayta ulash kerak.")

        return client

    async def close_account_client(self, account_id: int, session_name: str | None = None) -> None:
        client = self._clients.pop(account_id, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception as e:
                logger.warning(f"[Acc #{account_id}] Disconnect xatosi: {e}")
        if session_name:
            sess_file = self._session_path(session_name) + ".session"
            if os.path.exists(sess_file):
                try:
                    os.remove(sess_file)
                except OSError as e:
                    logger.warning(f"Session faylni o'chirishda xato: {e}")

    async def start_login(self, admin_id: int, phone: str) -> tuple[bool, str]:
        clean_phone = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
        if not clean_phone.startswith("+"):
            clean_phone = "+" + clean_phone
        digits_only = "".join(ch for ch in clean_phone if ch.isdigit())
        if len(digits_only) < 7:
            return False, "Telefon raqam formati noto'g'ri. Masalan: +998901234567"

        await self.cancel_login(admin_id)

        session_name = f"acc_{digits_only}"
        client = TelegramClient(self._session_path(session_name), API_ID, API_HASH)
        await client.connect()

        try:
            sent = await client.send_code_request(clean_phone)
            logger.info(f"[Login] Kod yuborildi: {clean_phone}")
        except Exception as e:
            logger.exception(f"[Login] Kod yuborishda xato ({clean_phone})")
            await client.disconnect()
            return False, f"Kod yuborishda xatolik: {e}"

        self._pending_logins[admin_id] = {
            "client": client,
            "phone": clean_phone,
            "session_name": session_name,
            "phone_code_hash": sent.phone_code_hash,
            "step": "waiting_code",
        }
        return True, "Tasdiqlash kodi yuborildi. Kelgan kodni yuboring (masalan, 12345 yoki 1-2-3-4-5):"

    async def submit_code(self, admin_id: int, code_text: str) -> tuple[str, str]:
        pending = self._pending_logins.get(admin_id)
        if not pending or pending.get("step") != "waiting_code":
            return "error", "Faol kirish jarayoni topilmadi. Qaytadan boshlang."

        code = "".join(ch for ch in code_text if ch.isdigit())
        if not code:
            return "error", "Kod raqamlardan iborat bo'lishi kerak."

        client: TelegramClient = pending["client"]
        try:
            await client.sign_in(
                phone=pending["phone"],
                code=code,
                phone_code_hash=pending["phone_code_hash"],
            )
            info = pending["phone"] + "|" + pending["session_name"]
            self._pending_logins.pop(admin_id, None)
            await client.disconnect()
            logger.info(f"[Login] Muvaffaqiyatli kirdi va sessiya yopildi: {pending['phone']}")
            return "done", info
        except SessionPasswordNeededError:
            pending["step"] = "waiting_2fa"
            return "need_2fa", "Akkauntda ikki bosqichli parol (2FA) yoqilgan. Parolni yuboring:"
        except (PhoneCodeInvalidError, PhoneCodeExpiredError):
            return "error", "Kod noto'g'ri yoki muddati o'tgan. Qayta yuboring:"
        except Exception as e:
            logger.exception("[Login] Kod tekshirishda kutilmagan xato")
            self._pending_logins.pop(admin_id, None)
            await client.disconnect()
            return "error", f"Kirishda xatolik: {e}"

    async def submit_2fa_password(self, admin_id: int, password: str) -> tuple[bool, str]:
        pending = self._pending_logins.get(admin_id)
        if not pending or pending.get("step") != "waiting_2fa":
            return False, "2FA kutilmayapti."

        client: TelegramClient = pending["client"]
        try:
            await client.sign_in(password=password)
            info = pending["phone"] + "|" + pending["session_name"]
            self._pending_logins.pop(admin_id, None)
            await client.disconnect()
            logger.info(f"[Login 2FA] Muvaffaqiyatli kirdi: {pending['phone']}")
            return True, info
        except Exception as e:
            logger.warning(f"[Login 2FA] Parol xato: {e}")
            return False, f"2FA parol xato: {e}"

    async def cancel_login(self, admin_id: int) -> None:
        pending = self._pending_logins.pop(admin_id, None)
        if pending and pending.get("client"):
            try:
                await pending["client"].disconnect()
            except Exception:
                pass

    def _rotate_accounts(self, accounts: list[dict]) -> list[dict]:
        if not accounts:
            return []
        start = self._rr_index % len(accounts)
        self._rr_index = (self._rr_index + 1) % len(accounts)
        return accounts[start:] + accounts[:start]

    @staticmethod
    def _extract_first_name(
        first_name: str,
        last_name: str,
        username: str | None,
        user_id: int | None,
        fallback_phone: str,
    ) -> tuple[str, str]:
        f_clean = first_name.strip()
        l_clean = last_name.strip()
        if f_clean and f_clean.lower() not in _TEMP_NAMES:
            return f_clean, l_clean
        if username:
            return f"@{username.lstrip('@')}", l_clean
        if user_id:
            return f"ID {user_id}", l_clean
        return fallback_phone, l_clean

    async def lookup_phone(self, phone: str) -> dict:
        async with self._lock:
            accounts = list_accounts()
            if not accounts:
                return {"status": "no_accounts"}

            active_accounts = self._rotate_accounts([a for a in accounts if a["status"] == "active"])
            if not active_accounts:
                logger.warning(f"[Lookup {phone}] Faol akkaunt yo'q.")
                return {"status": "all_limits_full"}

            any_check_completed = False
            any_flood_hit = False

            for acc in active_accounts:
                acc_id = acc["id"]
                try:
                    client = await self.get_client(acc)
                    normalized_phone_str = "+" + phone.lstrip("+")

                    contact_input = InputPhoneContact(
                        client_id=0,
                        phone=normalized_phone_str,
                        first_name="Contact",
                        last_name="",
                    )
                    logger.info(f"[Lookup {phone}] Acc #{acc_id} ({acc['phone']}) tekshirmoqda...")
                    result = await client(ImportContactsRequest([contact_input]))
                    increment_usage(acc_id)
                    any_check_completed = True

                    await asyncio.sleep(1.2)

                    if not result.users:
                        logger.info(f"[Lookup {phone}] Telegram yo'q yoki kontakt yopiq.")
                        return {"status": "not_found"}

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
                            logger.warning(f"[Lookup {phone}] GetUsersRequest xatosi: {u_err}")

                    real_first = (getattr(profile_user, "first_name", None) or "").strip()
                    real_last = (getattr(profile_user, "last_name", None) or "").strip()
                    username = getattr(profile_user, "username", None) or getattr(tg_user, "username", None)
                    real_phone = getattr(profile_user, "phone", None) or getattr(tg_user, "phone", None)
                    user_id = getattr(profile_user, "id", None) or user_id
                    access_hash = getattr(profile_user, "access_hash", None) or access_hash

                    first_name, last_name = self._extract_first_name(
                        real_first, real_last, username, user_id, normalized_phone_str
                    )

                    try:
                        if user_id is not None and access_hash is not None:
                            await client(
                                DeleteContactsRequest(id=[InputPeerUser(user_id=user_id, access_hash=access_hash)])
                            )
                        else:
                            await client(DeleteContactsRequest(id=[tg_user]))
                    except Exception as del_err:
                        logger.warning(f"[Lookup {phone}] Kontaktni o'chirishda xato: {del_err}")

                    target_key = None
                    if not username and user_id is not None and access_hash is not None:
                        target_key = self.store_lookup_target(
                            acc_id=acc_id,
                            phone="+" + str(real_phone or phone).lstrip("+"),
                            user_id=int(user_id),
                            access_hash=int(access_hash),
                        )

                    logger.info(
                        f"[Lookup {phone}] Topildi: id={user_id}, first='{first_name}', username={username}"
                    )

                    return {
                        "status": "found",
                        "contact": {
                            "phone_number": "+" + str(real_phone or phone).lstrip("+"),
                            "first_name": first_name,
                            "last_name": last_name,
                            "user_id": user_id,
                            "username": username,
                            "target_key": target_key,
                        },
                    }

                except FloodWaitError as e:
                    any_flood_hit = True
                    logger.warning(f"[Acc #{acc_id} {acc['phone']}] FloodWaitError: {e.seconds}s")
                    mark_account_limit_full(
                        acc_id,
                        wait_seconds=e.seconds,
                        reason=f"FloodWait: {e.seconds}s",
                    )
                    continue

                except RuntimeError as e:
                    logger.error(f"[Acc #{acc_id} {acc['phone']}] RuntimeError: {e}")
                    mark_account_disabled(acc_id, str(e))
                    continue

                except Exception as e:
                    logger.exception(f"[Acc #{acc_id} {acc['phone']}] Kutilmagan xato")
                    err_text = str(e).lower()
                    if "flood" in err_text or "limit" in err_text or "too many" in err_text:
                        any_flood_hit = True
                        mark_account_limit_full(acc_id, wait_seconds=3600, reason=f"Limit/Flood: {e}")
                    else:
                        mark_account_disabled(acc_id, f"{type(e).__name__}: {e}")
                    continue

            if any_check_completed:
                return {"status": "not_found"}

            remaining_active = [a for a in list_accounts() if a["status"] == "active"]
            if any_flood_hit and not remaining_active:
                return {"status": "all_limits_full"}

            return {"status": "not_found"}
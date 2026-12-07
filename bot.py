import asyncio
from html import escape
import logging
import re
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_IDS, BOT_TOKEN, DAILY_CHECK_LIMIT
from database import add_or_update_account, delete_account, init_db, list_accounts
from userbot_manager import UserbotManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("bot")

router = Router()
ub_manager = UserbotManager()
PHONE_REGEX = re.compile(r"^\+?\d{7,15}$")


class AddAccountFSM(StatesGroup):
    waiting_phone = State()
    waiting_code = State()
    waiting_2fa = State()


def is_admin(user_id: int | None) -> bool:
    return user_id is not None and user_id in ADMIN_IDS


def admin_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Akkaunt qo'shish", callback_data="adm:add")],
            [InlineKeyboardButton(text="📋 Akkauntlar ro'yxati", callback_data="adm:list")],
            [InlineKeyboardButton(text="🗑 Akkaunt o'chirish", callback_data="adm:del_menu")],
        ]
    )


def format_accounts_text() -> str:
    accounts = list_accounts()
    if not accounts:
        return "📭 Hozircha birorta ham Telegram akkaunt ulanmagan."

    lines = ["📊 <b>Ulangan akkauntlar holati:</b>\n"]
    for acc in accounts:
        st = acc["status"]
        if st == "active":
            badge = "🟢 Faol"
        elif st == "limit_full":
            badge = "🟡 Limit to'lgan"
        else:
            badge = "🔴 O'chirilgan / Xato"

        extra = ""
        if acc.get("blocked_until"):
            extra += f"\n   ⏳ Blok tugashi: <code>{acc['blocked_until'][:19]}</code>"
        if acc.get("last_error"):
            extra += f"\n   ⚠️ Sabab: <i>{escape(str(acc['last_error']))}</i>"

        lines.append(
            f"<b>#{acc['id']}</b> | <code>{escape(str(acc['phone']))}</code>\n"
            f"   Holat: <b>{badge}</b> | Bugun: <b>{acc['daily_used']}/{DAILY_CHECK_LIMIT}</b>{extra}"
        )
    return "\n\n".join(lines)


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Salom! Tekshirmoqchi bo'lgan telefon raqamni yuboring.\n"
        "Masalan: <code>+998910010101</code>"
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return
    await state.clear()
    await message.answer("🛠 <b>Admin panel</b>", reply_markup=admin_menu_kb())


@router.callback_query(F.data == "adm:back")
async def cb_admin_back(callback: CallbackQuery, state: FSMContext) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    await state.clear()
    await callback.message.edit_text("🛠 <b>Admin panel</b>", reply_markup=admin_menu_kb())
    await callback.answer()


@router.callback_query(F.data == "adm:list")
async def cb_admin_list(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Yangilash", callback_data="adm:list")],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="adm:back")],
        ]
    )
    await callback.message.edit_text(format_accounts_text(), reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data == "adm:add")
async def cb_admin_add(callback: CallbackQuery, state: FSMContext) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    await state.set_state(AddAccountFSM.waiting_phone)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="adm:cancel_add")]]
    )
    await callback.message.edit_text(
        "📱 Qo'shmoqchi bo'lgan Telegram akkaunt raqamini yuboring:\n"
        "Masalan: <code>+998901234567</code>",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data == "adm:cancel_add")
async def cb_cancel_add(callback: CallbackQuery, state: FSMContext) -> None:
    if not is_admin(callback.from_user.id):
        return
    await ub_manager.cancel_login(callback.from_user.id)
    await state.clear()
    await callback.message.edit_text("Bekor qilindi.\n\n🛠 <b>Admin panel</b>", reply_markup=admin_menu_kb())
    await callback.answer()


@router.message(AddAccountFSM.waiting_phone)
async def fsm_phone(message: Message, state: FSMContext) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return
    ok, msg_text = await ub_manager.start_login(message.from_user.id, message.text or "")
    if not ok:
        await message.answer(f"❌ {escape(msg_text)}")
        return
    await state.set_state(AddAccountFSM.waiting_code)
    await message.answer(f"✅ {escape(msg_text)}")


@router.message(AddAccountFSM.waiting_code)
async def fsm_code(message: Message, state: FSMContext) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return
    status, payload = await ub_manager.submit_code(message.from_user.id, message.text or "")
    if status == "done":
        phone, session_name = payload.split("|", 1)
        add_or_update_account(phone, session_name)
        await state.clear()
        await message.answer(
            f"🎉 Akkaunt muvaffaqiyatli ulandi: <code>{escape(phone)}</code>",
            reply_markup=admin_menu_kb(),
        )
    elif status == "need_2fa":
        await state.set_state(AddAccountFSM.waiting_2fa)
        await message.answer(f"🔐 {escape(payload)}")
    else:
        await message.answer(f"❌ {escape(payload)}")


@router.message(AddAccountFSM.waiting_2fa)
async def fsm_2fa(message: Message, state: FSMContext) -> None:
    if not is_admin(message.from_user.id if message.from_user else None):
        return
    ok, payload = await ub_manager.submit_2fa_password(message.from_user.id, message.text or "")
    if ok:
        phone, session_name = payload.split("|", 1)
        add_or_update_account(phone, session_name)
        await state.clear()
        await message.answer(
            f"🎉 2FA bilan akkaunt muvaffaqiyatli ulandi: <code>{escape(phone)}</code>",
            reply_markup=admin_menu_kb(),
        )
    else:
        await message.answer(f"❌ {escape(payload)}")


@router.callback_query(F.data == "adm:del_menu")
async def cb_del_menu(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    accounts = list_accounts()
    if not accounts:
        await callback.answer("O'chirish uchun akkaunt yo'q", show_alert=True)
        return

    buttons = [
        [InlineKeyboardButton(text=f"🗑 #{a['id']} {a['phone']} ({a['status']})", callback_data=f"adm:del:{a['id']}")]
        for a in accounts
    ]
    buttons.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="adm:back")])
    await callback.message.edit_text(
        "🗑 O'chirmoqchi bo'lgan akkauntni tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:del:"))
async def cb_delete_account(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    acc_id = int(callback.data.split(":")[-1])
    deleted = delete_account(acc_id)
    if deleted:
        await ub_manager.close_account_client(acc_id, deleted["session_name"])
        await callback.answer("O'chirildi", show_alert=True)
    else:
        await callback.answer("Topilmadi", show_alert=True)

    await callback.message.edit_text(format_accounts_text(), reply_markup=admin_menu_kb())


@router.callback_query(F.data.startswith("dm:"))
async def cb_send_dm(callback: CallbackQuery) -> None:
    target_key = callback.data.split(":", 1)[1]
    sender = callback.from_user
    sender_label = (
        f"@{sender.username}"
        if sender and sender.username
        else (sender.full_name if sender else "Foydalanuvchi")
    )

    dm_text = (
        "Assalomu alaykum! Siz bilan Telegram orqali bog'lanishmoqchi bo'lgan foydalanuvchi bor "
        f"({sender_label}). Javob berish uchun unga to'g'ridan-to'g'ri yozishingiz mumkin."
    )
    ok, msg = await ub_manager.send_dm_via_userbot(target_key, dm_text)
    await callback.answer(msg, show_alert=True)


@router.message(F.text)
async def handle_phone_lookup(message: Message) -> None:
    raw = (message.text or "").strip().replace(" ", "").replace("-", "")
    if not PHONE_REGEX.match(raw):
        await message.reply("Iltimos, to'g'ri telefon raqam yuboring. Masalan: <code>+998910010101</code>")
        return

    normalized_phone = raw if raw.startswith("+") else "+" + raw
    wait_msg = await message.reply("🔎 Tekshirilmoqda...")

    try:
        res = await ub_manager.lookup_phone(normalized_phone)
    except Exception as e:
        logger.exception(f"[Lookup {normalized_phone}] Handler darajasida kutilmagan xato: {e}")
        res = {"status": "not_found"}

    try:
        await wait_msg.delete()
    except Exception:
        pass

    if res["status"] == "no_accounts":
        await message.reply("⚠️ Tizimda birorta ham Telegram akkaunt ulanmagan (/admin).")
        return

    if res["status"] == "all_limits_full":
        await message.reply("⚠️ Hozircha barcha akkauntlar limit to'lgan. Birozdan keyin qayta urinib ko'ring.")
        return

    if res["status"] == "not_found":
        await message.reply("❌ Bu raqamda Telegram yo'q yoki kontakt yopiq.")
        return

    c = res["contact"]
    contact_kwargs = {
        "phone_number": str(c["phone_number"]),
        "first_name": str(c.get("first_name") or normalized_phone),
    }
    if c.get("last_name"):
        contact_kwargs["last_name"] = str(c["last_name"])
    if c.get("user_id") is not None:
        contact_kwargs["user_id"] = int(c["user_id"])

    await message.reply_contact(**contact_kwargs)

    if not c.get("username") and c.get("target_key"):
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📩 Userbot orqali yozish", callback_data=f"dm:{c['target_key']}")]
            ]
        )
        await message.answer(
            "Ushbu foydalanuvchida <b>username</b> yo'q. Agar xohlasangiz, userbot akkaunt orqali unga aloqa xabari yuborishim mumkin:",
            reply_markup=kb,
        )


async def main() -> None:
    init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)
    logger.info("Bot ishga tushdi...")
    try:
        await dp.start_polling(bot)
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Bot to'xtatildi.")
    except TelegramNetworkError as e:
        logger.error(f"Telegram tarmoq xatosi: {e}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
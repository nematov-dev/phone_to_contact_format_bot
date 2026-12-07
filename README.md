# Telegram Phone Lookup Bot (Aiogram 3 + Telethon)

A Telegram bot built with **Aiogram 3**, **Telethon**, and **SQLite** that checks whether a phone number is registered on Telegram and replies with the contact card. It supports a multi-account pool with automatic failover when an account hits its daily quota or encounters a `FloodWaitError`, plus an interactive `/admin` panel for managing accounts.

## Features

- **Phone Number Lookup & Contact Reply:** Accepts a phone number (e.g., `+998910010101`), checks Telegram via Telethon, and replies directly to the user's message with `reply_contact`.
- **Automatic Contact Cleanup:** Deletes temporarily imported contacts via `DeleteContactsRequest` so account address books do not fill up.
- **Multi-Account Failover & Limit Tracking:** Automatically switches to the next available active account when an account reaches `DAILY_CHECK_LIMIT` or triggers `FloodWaitError`, and notifies the user when all accounts have reached their limits.
- **Admin Panel (`/admin`):**
  - Add new Telegram accounts interactively (phone number, verification code, and optional 2FA password).
  - View account statuses (`active`, `limit_full`, `disabled`), daily usage counters, and block expiration timestamps.
  - Delete accounts and remove their local `.session` files.

## Project Structure

```text
.
├── bot.py              # Aiogram 3 bot handlers, FSM flows, and /admin panel
├── userbot_manager.py  # Telethon client management, login flow, and contact lookup
├── database.py         # SQLite schema, quota tracking, and account status helpers
├── config.py           # Environment/config settings and limits
├── .gitignore
└── README.md
```

## Setup & Installation

1. **Clone the repository:**

   ```bash
   git clone <your-repo-url>
   cd <your-repo-directory>
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # Linux / macOS
   source .venv/bin/activate
   ```

3. **Install dependencies:**

   ```bash
   pip install aiogram telethon
   ```

4. **Configure credentials in `config.py`:**

   - Set `BOT_TOKEN` from `@BotFather`.
   - Set `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org).
   - Add your Telegram user ID to `ADMIN_IDS`.
   - Adjust `DAILY_CHECK_LIMIT` as needed.

5. **Run the bot:**

   ```bash
   python bot.py
   ```

## Usage Notes & Safety

- **Use secondary accounts:** Avoid connecting your primary personal account to automated lookup scripts, as heavy contact imports can trigger temporary restrictions or bans.
- **Keep sessions private:** `.session` files and `bot_data.db` are ignored by `.gitignore` because they contain sensitive session and account data.
- **Privacy settings:** If a target user restricts who can find or view them by phone number, lookup results may be limited or unavailable.
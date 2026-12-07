from datetime import datetime, timedelta
import sqlite3
import threading
from config import DAILY_CHECK_LIMIT, DB_PATH

_lock = threading.Lock()
MAX_ACCOUNT_CONTACTS = 4500


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT UNIQUE NOT NULL,
                session_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active', -- 'active' | 'limit_full' | 'disabled'
                daily_used INTEGER NOT NULL DEFAULT 0,
                contacts_saved INTEGER NOT NULL DEFAULT 0,
                last_reset_date TEXT NOT NULL,
                blocked_until TEXT,
                last_error TEXT
            )
        """)
        cols = [r["name"] for r in cur.execute("PRAGMA table_info(accounts)").fetchall()]
        if "contacts_saved" not in cols:
            cur.execute("ALTER TABLE accounts ADD COLUMN contacts_saved INTEGER NOT NULL DEFAULT 0")
        conn.commit()
        conn.close()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _refresh_account_row(row: sqlite3.Row) -> dict:
    acc = dict(row)
    today = _today_str()
    now = datetime.now()

    changed = False
    if acc["last_reset_date"] != today:
        acc["daily_used"] = 0
        acc["last_reset_date"] = today
        if acc["status"] == "limit_full" and not acc["blocked_until"] and acc["contacts_saved"] < MAX_ACCOUNT_CONTACTS:
            acc["status"] = "active"
        changed = True

    if acc["blocked_until"]:
        try:
            until_dt = datetime.fromisoformat(acc["blocked_until"])
            if now >= until_dt:
                acc["blocked_until"] = None
                acc["last_error"] = None
                if (
                    acc["status"] == "limit_full"
                    and acc["daily_used"] < DAILY_CHECK_LIMIT
                    and acc["contacts_saved"] < MAX_ACCOUNT_CONTACTS
                ):
                    acc["status"] = "active"
                changed = True
        except ValueError:
            acc["blocked_until"] = None
            changed = True

    if acc["status"] == "active" and acc["daily_used"] >= DAILY_CHECK_LIMIT:
        acc["status"] = "limit_full"
        acc["last_error"] = f"Kunlik limit ({DAILY_CHECK_LIMIT}) to'lgan"
        changed = True

    if acc["status"] == "active" and acc["contacts_saved"] >= MAX_ACCOUNT_CONTACTS:
        acc["status"] = "limit_full"
        acc["last_error"] = f"Kontaktlar bazasi to'lgan ({MAX_ACCOUNT_CONTACTS})"
        changed = True

    if changed:
        with _lock:
            conn = get_conn()
            conn.execute(
                """
                UPDATE accounts
                SET status = ?, daily_used = ?, contacts_saved = ?, last_reset_date = ?, blocked_until = ?, last_error = ?
                WHERE id = ?
                """,
                (
                    acc["status"],
                    acc["daily_used"],
                    acc["contacts_saved"],
                    acc["last_reset_date"],
                    acc["blocked_until"],
                    acc["last_error"],
                    acc["id"],
                ),
            )
            conn.commit()
            conn.close()

    return acc


def add_or_update_account(phone: str, session_name: str) -> None:
    today = _today_str()
    with _lock:
        conn = get_conn()
        conn.execute(
            """
            INSERT INTO accounts (phone, session_name, status, daily_used, contacts_saved, last_reset_date, blocked_until, last_error)
            VALUES (?, ?, 'active', 0, 0, ?, NULL, NULL)
            ON CONFLICT(phone) DO UPDATE SET
                session_name = excluded.session_name,
                status = 'active',
                blocked_until = NULL,
                last_error = NULL
            """,
            (phone, session_name, today),
        )
        conn.commit()
        conn.close()


def list_accounts() -> list[dict]:
    with _lock:
        conn = get_conn()
        rows = conn.execute("SELECT * FROM accounts ORDER BY id ASC").fetchall()
        conn.close()
    return [_refresh_account_row(r) for r in rows]


def get_account_by_id(account_id: int) -> dict | None:
    with _lock:
        conn = get_conn()
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        conn.close()
    return _refresh_account_row(row) if row else None


def delete_account(account_id: int) -> dict | None:
    acc = get_account_by_id(account_id)
    if not acc:
        return None
    with _lock:
        conn = get_conn()
        conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        conn.commit()
        conn.close()
    return acc


def increment_usage(account_id: int, saved_contact: bool = False) -> dict | None:
    acc = get_account_by_id(account_id)
    if not acc:
        return None
    new_used = acc["daily_used"] + 1
    new_saved = acc["contacts_saved"] + (1 if saved_contact else 0)

    new_status = acc["status"]
    err = acc["last_error"]

    if new_used >= DAILY_CHECK_LIMIT:
        new_status = "limit_full"
        err = f"Kunlik limit ({DAILY_CHECK_LIMIT}) to'lgan"
    elif new_saved >= MAX_ACCOUNT_CONTACTS:
        new_status = "limit_full"
        err = f"Kontaktlar bazasi to'lgan ({MAX_ACCOUNT_CONTACTS})"

    with _lock:
        conn = get_conn()
        conn.execute(
            "UPDATE accounts SET daily_used = ?, contacts_saved = ?, status = ?, last_error = ? WHERE id = ?",
            (new_used, new_saved, new_status, err, account_id),
        )
        conn.commit()
        conn.close()
    return get_account_by_id(account_id)


def mark_account_limit_full(account_id: int, wait_seconds: int = 3600, reason: str = "Limit to'lgan") -> None:
    blocked_until = (datetime.now() + timedelta(seconds=max(60, wait_seconds))).isoformat()
    with _lock:
        conn = get_conn()
        conn.execute(
            """
            UPDATE accounts
            SET status = 'limit_full', blocked_until = ?, last_error = ?
            WHERE id = ?
            """,
            (blocked_until, reason, account_id),
        )
        conn.commit()
        conn.close()


def mark_account_disabled(account_id: int, reason: str) -> None:
    with _lock:
        conn = get_conn()
        conn.execute(
            "UPDATE accounts SET status = 'disabled', last_error = ? WHERE id = ?",
            (reason[:200], account_id),
        )
        conn.commit()
        conn.close()
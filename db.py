import contextlib
import crypto
import sqlite3
import datetime as dt
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo


MOSCOW_TZ = ZoneInfo("Europe/Moscow")
DB_PATH = Path(__file__).parent / "data" / "bot.db"
EMPTY_RUNS_TO_CONFIRM = 3
ERRORS_KEEP_DAYS = 30


class UserNotFound(Exception):
    """Пользователя с таким telegram_id нет в БД."""


@contextlib.contextmanager
def get_connection():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with get_connection() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                login TEXT,
                password TEXT,
                calendar_id TEXT,
                last_sync_at TEXT,
                last_status TEXT,
                last_error TEXT,
                last_error_detail TEXT,
                notified INTEGER NOT NULL DEFAULT 0,
                admin_notified INTEGER NOT NULL DEFAULT 0,
                google_token TEXT,
                reminders_enabled INTEGER NOT NULL DEFAULT 1,
                reminder_minutes TEXT NOT NULL DEFAULT '5,15,30'
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS lessons (
                telegram_id INTEGER NOT NULL,
                uid_disc TEXT NOT NULL,
                start_at TEXT NOT NULL,
                end_at TEXT NOT NULL,
                summary TEXT NOT NULL,
                room TEXT NOT NULL DEFAULT '',
                lecturer TEXT NOT NULL DEFAULT '',
                lesson_type TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (telegram_id, uid_disc, start_at)
            )
        """)
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(users)")]
        if "ics_token" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN ics_token TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_ics_token ON users(ics_token)"
        )
        if "empty_runs" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN empty_runs INTEGER NOT NULL DEFAULT 0"
            )
        if "purge_calendar" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN purge_calendar INTEGER NOT NULL DEFAULT 0"
            )
        if "sdo_color" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN sdo_color TEXT NOT NULL DEFAULT ''"
            )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS errors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                error_type TEXT NOT NULL,
                message TEXT NOT NULL,
                traceback TEXT NOT NULL,
                telegram_id INTEGER,
                reported INTEGER NOT NULL DEFAULT 0
            )
        """)


def save_reminders(telegram_id, enabled, minutes):
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE users
            SET reminders_enabled = ?, reminder_minutes = ?
            WHERE telegram_id = ?
            """,
            (
                1 if enabled else 0,
                ",".join(str(m) for m in minutes),
                telegram_id,
            ),
        )


def save_sdo_color(telegram_id, color):
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET sdo_color = ? WHERE telegram_id = ?",
            (color, telegram_id),
        )


def same_login(first, second):
    return (first or "").strip().lower() == (second or "").strip().lower()


def save_user(telegram_id, login, password, google_token, calendar_id):
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT login FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        account_changed = existing is not None and not same_login(existing["login"], login)

        conn.execute(
            """
            INSERT INTO users (telegram_id, login, password, google_token, calendar_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                login = excluded.login,
                password = excluded.password,
                google_token = excluded.google_token,
                calendar_id = excluded.calendar_id
            """,
            (
                telegram_id,
                login,
                crypto.encrypt(password),
                crypto.encrypt(google_token),
                calendar_id,
            ),
        )

        if account_changed:
            conn.execute(
                "UPDATE users SET purge_calendar = 1, empty_runs = 0 WHERE telegram_id = ?",
                (telegram_id,),
            )
            conn.execute("DELETE FROM lessons WHERE telegram_id = ?", (telegram_id,))


def delete_user(telegram_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM lessons WHERE telegram_id = ?", (telegram_id,))
        conn.execute(
            "UPDATE errors SET telegram_id = NULL WHERE telegram_id = ?",
            (telegram_id,),
        )
        cursor = conn.execute("DELETE FROM users WHERE telegram_id = ?", (telegram_id,))
        return cursor.rowcount > 0


def clear_purge(telegram_id):
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET purge_calendar = 0 WHERE telegram_id = ?",
            (telegram_id,),
        )


def decrypt_google_token(user):
    if not user["google_token"]:
        return None
    return crypto.decrypt(user["google_token"])


def get_user(telegram_id):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()


def get_all_users():
    with get_connection() as conn:
        return conn.execute(
        """
        SELECT *
        FROM users
        """
        ).fetchall()


def get_password(telegram_id):
    user = get_user(telegram_id)
    if user is None:
        raise UserNotFound(f"Пользователь {telegram_id} не найден")
    
    return crypto.decrypt(user["password"])


def save_sync_result(telegram_id, status, error, detail=None):
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE users
            SET
                last_sync_at = ?,
                last_status = ?,
                last_error = ?,
                last_error_detail = ?,
                notified = CASE WHEN ? = 'ok' THEN 0
                ELSE notified END,
                admin_notified = CASE WHEN ? = 'ok' THEN 0
                ELSE admin_notified END
            WHERE telegram_id = ?
            """,
            (
                dt.datetime.now(tz=MOSCOW_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                status,
                error,
                detail,
                status,
                status,
                telegram_id,
            ),
        )


def get_users_to_notify():
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT
                telegram_id,
                last_status,
                last_error,
                last_error_detail
            FROM users
            WHERE last_status = 'user_error' AND notified = 0
            """
        ).fetchall()


def mark_notified(telegram_id):
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE users
            SET notified = 1
            WHERE telegram_id = ?
            """,
            (telegram_id,),
        )


def get_users_for_admin():
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT telegram_id, login, last_status, last_error, last_error_detail
            FROM users
            WHERE last_status IN ('error', 'partial', 'user_error')
              AND admin_notified = 0
            """
        ).fetchall()


def mark_admin_notified(telegram_ids):
    if not telegram_ids:
        return
    placeholders = ",".join("?" * len(telegram_ids))
    with get_connection() as conn:
        conn.execute(
            f"UPDATE users SET admin_notified = 1 WHERE telegram_id IN ({placeholders})",
            telegram_ids,
        )


def save_lessons(telegram_id, lessons):
    rows = [
        (
            telegram_id,
            lesson["uid_disc"],
            lesson["start"].isoformat(),
            lesson["end"].isoformat(),
            lesson["summary"],
            lesson["room"],
            lesson["lecturer"],
            lesson["type"],
        )
        for lesson in lessons
    ]
    with get_connection() as conn:
        conn.execute("DELETE FROM lessons WHERE telegram_id = ?", (telegram_id,))
        conn.executemany(
            """
            INSERT OR REPLACE INTO lessons
            (telegram_id, uid_disc, start_at, end_at, summary, room, lecturer, lesson_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )


def store_lessons(telegram_id, lessons, count_empty=True):
    if lessons:
        save_lessons(telegram_id, lessons)
        with get_connection() as conn:
            conn.execute(
                "UPDATE users SET empty_runs = 0 WHERE telegram_id = ?",
                (telegram_id,),
            )
        return True

    with get_connection() as conn:
        if count_empty:
            conn.execute(
                "UPDATE users SET empty_runs = empty_runs + 1 WHERE telegram_id = ?",
                (telegram_id,),
            )
        row = conn.execute(
            "SELECT empty_runs FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()

    if row is None or row["empty_runs"] < EMPTY_RUNS_TO_CONFIRM:
        return False

    save_lessons(telegram_id, [])
    return True


def get_user_lessons(telegram_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM lessons WHERE telegram_id = ? ORDER BY start_at",
            (telegram_id,),
        ).fetchall()
    return [
        {
            "uid_disc": row["uid_disc"],
            "summary": row["summary"],
            "room": row["room"],
            "lecturer": row["lecturer"],
            "type": row["lesson_type"],
            "start": dt.datetime.fromisoformat(row["start_at"]),
            "end": dt.datetime.fromisoformat(row["end_at"]),
        }
        for row in rows
    ]


def get_or_create_ics_token(telegram_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT ics_token FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row is None:
            raise UserNotFound(f"Пользователь {telegram_id} не найден")
        if row["ics_token"]:
            return row["ics_token"]
        token = secrets.token_urlsafe(32)
        conn.execute(
            "UPDATE users SET ics_token = ? WHERE telegram_id = ?",
            (token, telegram_id),
        )
        return token


def reset_ics_token(telegram_id):
    token = secrets.token_urlsafe(32)
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET ics_token = ? WHERE telegram_id = ?",
            (token, telegram_id),
        )
    return token


def get_user_by_ics_token(token):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE ics_token = ?", (token,)
        ).fetchone()


def log_error(source, error_type, message, tb, telegram_id):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO errors
            (created_at, source, error_type, message, traceback, telegram_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                dt.datetime.now(tz=MOSCOW_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                source,
                error_type,
                message[:500],
                tb[-4000:],
                telegram_id,
            ),
        )


def get_unreported_errors():
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, source, error_type FROM errors WHERE reported = 0 ORDER BY id"
        ).fetchall()


def mark_errors_reported(max_id):
    with get_connection() as conn:
        conn.execute(
            "UPDATE errors SET reported = 1 WHERE reported = 0 AND id <= ?",
            (max_id,),
        )


def get_recent_errors(limit=10):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT id, created_at, source, error_type, message
            FROM errors
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def get_error(error_id):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM errors WHERE id = ?", (error_id,)
        ).fetchone()


def delete_old_errors(days=ERRORS_KEEP_DAYS):
    cutoff = (
        dt.datetime.now(tz=MOSCOW_TZ) - dt.timedelta(days=days)
    ).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM errors WHERE reported = 1 AND created_at < ?",
            (cutoff,),
        )
        return cursor.rowcount
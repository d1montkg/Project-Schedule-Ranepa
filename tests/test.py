import getpass
import os
import crypto
import db
import sync
from dotenv import load_dotenv

load_dotenv()
db.init_db()

login = input("Логин ЛК: ").strip()
password = getpass.getpass("Пароль ЛК: ")

lessons = sync.get_lessons(login, password)

with db.get_connection() as conn:
    lowest = conn.execute("SELECT MIN(telegram_id) FROM users").fetchone()[0]
    tid = -1 if lowest is None or lowest >= 0 else lowest - 1
    conn.execute(
        "INSERT INTO users (telegram_id, login, password) VALUES (?, ?, ?)",
        (tid, login, crypto.encrypt(password)),
    )

db.save_lessons(tid, lessons)
token = db.get_or_create_ics_token(tid)
print(f"Пар: {len(lessons)}")
print(f"{os.environ['ICS_BASE_URL'].rstrip('/')}/cal/{token}.ics")
import logging
import socket
import sys
import time
import db
import crypto
import sync
import reminders
import sdo
import functools

from pathlib import Path


LOG_PATH = Path(__file__).parent / "data" / "sync_all.log"
log = logging.getLogger(__name__)


def setup_logging():
    LOG_PATH.parent.mkdir(exist_ok=True)
    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8"
    )
    logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)


def internet_ok(host="my.ranepa.ru", port=443, timeout=5):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def wait_for_internet(attempts=5, pause=60):
    for attempt in range(1, attempts + 1):
        if internet_ok():
            return True
        log.warning("Нет связи с ЛК, попытка %s из %s", attempt, attempts)
        if attempt != attempts:
            time.sleep(pause)

    return False


def sync_user(user):
    password = crypto.decrypt(user["password"])
    enabled, minutes = reminders.user_settings(user)
    return sync.run_sync(
        user["login"], password, db.decrypt_google_token(user),
        user["calendar_id"], enabled, minutes,
        on_lessons=functools.partial(db.store_lessons, user["telegram_id"]),
        purge=bool(user["purge_calendar"]),
        on_purged=functools.partial(db.clear_purge, user["telegram_id"]),
        sdo_color=sdo.user_color(user),
    )


def sync_all_users():
    site_down = None

    for user in db.get_all_users():
        telegram_id = user["telegram_id"]

        if site_down is not None:
            message, detail = site_down
            log.info("user %s: пропущен, ЛК отдаёт не JSON", telegram_id)
            db.save_sync_result(telegram_id, "error", message, detail)
            continue

        try:
            status, message, detail = sync_user(user)

            error = None if status == "ok" else message
            log.info("user %s: %s | %s", telegram_id, message, detail)
            db.save_sync_result(telegram_id, status, error, detail)

            if (detail or "").startswith("NotJsonResponse"):
                site_down = (message, detail)
                log.warning(
                    "ЛК отдаёт не JSON, остальные пользователи в этом запуске пропущены"
                )

        except Exception as e:
            log.exception("Сбой у пользователя %s", telegram_id)
            db.save_sync_result(
                telegram_id,
                "error",
                "Синхронизация не выполнена. Сбой на стороне бота, я уже знаю о проблеме.",
                type(e).__name__,
            )


def main():
    db.init_db()

    if not wait_for_internet():
        log.error("Интернета нет, синхронизация отменена")
        sys.exit(1)

    sync_all_users()


if __name__ == "__main__":
    setup_logging()
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log.exception("sync_all упал до обработки пользователей")
        raise
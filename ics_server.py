import logging
from pathlib import Path

from flask import Flask, Response, abort
from waitress import serve

import db
import ics_export
import reminders
import sdo

HOST = "127.0.0.1"
PORT = 8080
LOG_PATH = Path(__file__).parent / "data" / "ics_server.log"

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)
logging.getLogger("werkzeug").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

app = Flask(__name__)


@app.get("/cal/<token>.ics")
def calendar(token):
    user = db.get_user_by_ics_token(token)
    if user is None:
        abort(404)

    enabled, minutes = reminders.user_settings(user)
    lessons = db.get_user_lessons(user["telegram_id"])
    body = ics_export.build_ics(
        lessons,
        minutes if enabled else [],
        sdo_mark=bool(sdo.user_color(user)),
    )

    log.info("ics: пользователь %s, пар %s", user["telegram_id"], len(lessons))
    return Response(
        body,
        mimetype="text/calendar",
        headers={
            "Cache-Control": "no-cache",
            "Content-Disposition": 'inline; filename="schedule.ics"',
        },
    )


def main():
    db.init_db()
    log.info("ICS-сервер запущен на %s:%s", HOST, PORT)
    print(f"ICS-сервер слушает {HOST}:{PORT}, остановка: Ctrl+C", flush=True)
    serve(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
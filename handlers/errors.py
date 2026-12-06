import asyncio
import logging
import traceback

import db
from telegram import Update
from telegram.error import BadRequest, NetworkError as TelegramNetworkError
from telegram.ext import ContextTypes

from handlers.common import ADMIN_ID


logger = logging.getLogger(__name__)


def is_transient_telegram_error(error):
    return (
        isinstance(error, TelegramNetworkError)
        and not isinstance(error, BadRequest)
    )


async def error_handler(update, context):
    error = context.error
    if is_transient_telegram_error(error):
        logger.warning(
            "Сетевой сбой Telegram: %s: %s", type(error).__name__, error
        )
        return

    logger.error("Unhandled exception", exc_info=error)

    user_id = None
    if isinstance(update, Update) and update.effective_user:
        user_id = update.effective_user.id

    if context.job is not None:
        source = f"job {context.job.name}"
    elif isinstance(update, Update):
        source = "handler"
    else:
        source = "other"

    tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    try:
        await asyncio.to_thread(
            db.log_error, source, type(error).__name__, str(error), tb, user_id
        )
    except Exception:
        logger.exception("Не записалась ошибка в БД")

    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "Что-то пошло не так, администратор уведомлён. Попробуй позже."
            )
        except Exception:
            logger.exception("Failed to notify user")


async def errors_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if context.args:
        arg = context.args[0].lstrip("#")
        if not arg.isdigit():
            await update.effective_message.reply_text(
                "Нужен номер ошибки, например: /errors 12"
            )
            return

        row = await asyncio.to_thread(db.get_error, int(arg))
        if row is None:
            await update.effective_message.reply_text("Ошибки с таким номером нет.")
            return

        header = (
            f"#{row['id']} {row['created_at']} {row['source']}\n"
            f"{row['error_type']}: {row['message']}\n"
            f"Пользователь: {row['telegram_id'] or '-'}\n\n"
        )
        room = 4000 - len(header)
        tb = row["traceback"]
        if len(tb) > room:
            tb = "…" + tb[-(room - 1):]
        await update.effective_message.reply_text(header + tb)
        return

    rows = await asyncio.to_thread(db.get_recent_errors, 10)
    if not rows:
        await update.effective_message.reply_text("Ошибок нет.")
        return

    text = "\n\n".join(
        f"#{r['id']} {r['created_at']} {r['source']}\n"
        f"{r['error_type']}: {(r['message'].splitlines() or [''])[0]}"
        for r in rows
    )
    await update.effective_message.reply_text(
        text[:3900] + "\n\nПолный traceback: /errors <номер>"
    )

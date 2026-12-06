import asyncio
import html
import logging
from collections import Counter

import db
from telegram.ext import ContextTypes

from handlers.common import ADMIN_ID, credentials_markup


logger = logging.getLogger(__name__)


async def errors_job(context: ContextTypes.DEFAULT_TYPE):
    errors = await asyncio.to_thread(db.get_unreported_errors)
    if not errors:
        return

    counts = Counter((e["source"], e["error_type"]) for e in errors)
    lines = [
        f"{source}: {error_type} ×{n}"
        for (source, error_type), n in counts.most_common(5)
    ]
    text = f"Новых ошибок: {len(errors)}\n" + "\n".join(lines) + "\n\n/errors: последние"

    try:
        await context.bot.send_message(chat_id=ADMIN_ID, text=text)
    except Exception:
        logger.exception("Не отправилась сводка ошибок админу")
        return

    await asyncio.to_thread(db.mark_errors_reported, errors[-1]["id"])


async def cleanup_errors_job(context: ContextTypes.DEFAULT_TYPE):
    deleted = await asyncio.to_thread(db.delete_old_errors)
    if deleted:
        logger.info("Удалено старых записей errors: %s", deleted)


async def notify_job(context: ContextTypes.DEFAULT_TYPE):
    users = await asyncio.to_thread(db.get_users_to_notify)
    for u in users:
        text = u["last_error"]
        try:
            await context.bot.send_message(
                chat_id=u["telegram_id"],
                text=text,
                reply_markup=credentials_markup(u["last_error_detail"]),
            )
        except Exception:
            logger.exception("Не отправилось пользователю %s", u["telegram_id"])
            continue
        await asyncio.to_thread(db.mark_notified, u["telegram_id"])


async def admin_job(context: ContextTypes.DEFAULT_TYPE):
    users = await asyncio.to_thread(db.get_users_for_admin)
    if not users:
        return

    groups = {}
    for u in users:
        error = (u["last_error_detail"] or u["last_error"] or "—")[:300]
        groups.setdefault((u["last_status"], error), []).append(u)

    shown_groups = list(groups.items())[:10]
    icons = {"error": "🔴", "partial": "🟠", "user_error": "🟡"}

    lines = [f"<b>Проблемы синхронизации: {len(users)}</b>"]
    shown_ids = []
    for (status, error), group in shown_groups:
        shown_ids.extend(u["telegram_id"] for u in group)
        icon = icons.get(status, "⚪")
        ids = ", ".join(f"<code>{u['telegram_id']}</code>" for u in group[:10])
        if len(group) > 10:
            ids += f" и ещё {len(group) - 10}"

        if len(group) == 1:
            login = html.escape(group[0]["login"] or "—")
            header = f"{icon} <b>{status}</b>\nid: {ids}\nЛК: {login}"
        else:
            header = f"{icon} <b>{status} ×{len(group)}</b>\nid: {ids}"
        lines.append(f"\n{header}\n{html.escape(error)}")

    hidden = len(users) - len(shown_ids)
    if hidden > 0:
        lines.append(f"\nи ещё {hidden}")
    text = "\n".join(lines)

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID, text=text, parse_mode="HTML"
        )
    except Exception:
        logger.exception("Не отправилась сводка админу")
        return

    await asyncio.to_thread(db.mark_admin_notified, shown_ids)
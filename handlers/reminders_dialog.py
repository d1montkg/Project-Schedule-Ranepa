import asyncio

import db
import reminders as reminders
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler, CommandHandler, ConversationHandler,
    ContextTypes, MessageHandler,
)

from handlers.common import text_only


REMINDER_INPUT = 10


async def reminders_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "Пришли, за сколько минут до пары напомнить: числа через запятую или "
        "пробел, например 10, 30, 60.\n"
        f"До {reminders.MAX_REMINDERS} значений, каждое от 1 до "
        f"{reminders.MAX_MINUTES} минут. 1 час = 60, 1 день = 1440.\n"
        "Отмена: /cancel"
    )
    return REMINDER_INPUT


async def reminders_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.effective_message.reply_text("Сначала пройди регистрацию: /start")
        return
    text, markup = reminders_menu(user)
    await update.effective_message.reply_text(text, reply_markup=markup)


def reminders_menu(user):
    enabled, minutes = reminders.user_settings(user)
    if enabled:
        text = f"Напоминания включены: за {reminders.describe(minutes)} до начала пары."
    else:
        text = "Напоминания выключены."

    toggle = "Выключить" if enabled else "Включить"
    presets = [
        InlineKeyboardButton(label, callback_data=f"rem:preset:{key}")
        for key, (label, _) in reminders.PRESETS.items()
    ]
    keyboard = [
        [InlineKeyboardButton(toggle, callback_data="rem:toggle")],
        presets[:2],
        presets[2:],
        [InlineKeyboardButton("Свой вариант", callback_data="rem:custom")],
    ]
    return text, InlineKeyboardMarkup(keyboard)


async def reminders_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    user = await asyncio.to_thread(db.get_user, user_id)
    if user is None:
        await query.edit_message_text("Сначала пройди регистрацию: /start")
        return

    enabled, minutes = reminders.user_settings(user)
    parts = query.data.split(":")
    if parts[1] == "toggle":
        enabled = not enabled
    elif parts[1] == "preset":
        preset = reminders.PRESETS.get(parts[2])
        if preset is None:
            return
        enabled = True
        minutes = preset[1]

    await asyncio.to_thread(db.save_reminders, user_id, enabled, minutes)
    user = await asyncio.to_thread(db.get_user, user_id)
    text, markup = reminders_menu(user)
    text += "\n\nПрименю при ближайшей синхронизации (до 2 часов). Чтобы сразу, нажми /sync."
    try:
        await query.edit_message_text(text, reply_markup=markup)
    except BadRequest:
        pass


async def reminders_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        minutes = reminders.parse_minutes(update.message.text)
    except reminders.ReminderError as e:
        await update.message.reply_text(f"{e}\nПопробуй ещё раз или /cancel.")
        return REMINDER_INPUT

    await asyncio.to_thread(
        db.save_reminders, update.effective_user.id, True, minutes
    )
    await update.message.reply_text(
        f"Готово: напоминания за {reminders.describe(minutes)} до начала пары. "
        "Применю при ближайшей синхронизации (до 2 часов), чтобы сразу, нажми /sync."
    )
    return ConversationHandler.END


async def reminders_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


async def reminders_restart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reminders_command(update, context)
    return ConversationHandler.END


reminders_conv = ConversationHandler(
    entry_points=[CallbackQueryHandler(reminders_custom, pattern="^rem:custom$")],
    states={REMINDER_INPUT: [MessageHandler(text_only, reminders_input)]},
    fallbacks=[
        CommandHandler("cancel", reminders_cancel),
        CommandHandler("reminders", reminders_restart),
    ],
    allow_reentry=True,
    conversation_timeout=300,
)

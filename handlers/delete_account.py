import asyncio

import db
import google_auth
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.ext import ContextTypes, ConversationHandler


CONFIRM_TEXT = (
    "Стереть тебя из бота?\n\n"
    "Будут удалены логин и пароль от ЛК, доступ к Google, сохранённые пары и "
    "ссылка для iPhone. Доступ бота к твоему Google-аккаунту будет отозван, "
    "автообновление для тебя прекратится.\n\n"
    "Календарь и события в Google останутся, их можно удалить вручную.\n\n"
    "Это действие нельзя отменить."
)


def confirm_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Да, стереть меня", callback_data="delete:confirm")],
        [InlineKeyboardButton("Отмена", callback_data="delete:cancel")],
    ])


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.effective_message.reply_text(
            "Тебя нет в базе, стирать нечего. Регистрация: /start"
        )
        return

    await update.effective_message.reply_text(
        CONFIRM_TEXT, reply_markup=confirm_keyboard()
    )


async def delete_ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user = await asyncio.to_thread(db.get_user, query.from_user.id)
    if user is None:
        await query.edit_message_text("Тебя нет в базе, стирать нечего.")
        return ConversationHandler.END

    await query.edit_message_text(CONFIRM_TEXT, reply_markup=confirm_keyboard())
    return ConversationHandler.END


async def delete_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data.split(":", 1)[1]
    telegram_id = query.from_user.id

    if action == "cancel":
        await query.edit_message_text("Отменено, данные на месте.")
        return

    user = await asyncio.to_thread(db.get_user, telegram_id)
    if user is None:
        await query.edit_message_text("Тебя уже нет в базе, стирать нечего.")
        return

    token = await asyncio.to_thread(db.decrypt_google_token, user)
    revoked = bool(token) and await asyncio.to_thread(google_auth.revoke_token, token)
    await asyncio.to_thread(db.delete_user, telegram_id)
    context.user_data.clear()

    lines = [
        "Готово, ты стёрт из бота: логин и пароль от ЛК, доступ к Google, "
        "сохранённые пары и ссылка для iPhone удалены."
    ]
    if revoked:
        lines.append("Доступ бота к твоему Google-аккаунту отозван.")
    else:
        lines.append(
            "Отозвать доступ бота к Google можно самому: myaccount.google.com/permissions."
        )
    lines.append("Календарь и события в Google остались, их можно удалить вручную.")

    await query.edit_message_text("\n".join(lines))
    await query.message.reply_text(
        "Чтобы вернуться, отправь /start.", reply_markup=ReplyKeyboardRemove()
    )
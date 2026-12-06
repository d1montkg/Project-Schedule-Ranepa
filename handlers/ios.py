import asyncio
import html
import os

import db
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes


load_dotenv()


ICS_BASE_URL = os.environ.get("ICS_BASE_URL", "").rstrip("/")
IOS_TEXT = (
    "Подписка для календаря iPhone.\n\n"
    "1. Настройки → Календарь → Учётные записи → Новая учётная запись → Другое → Добавить подписной календарь.\n"
    "2. Вставь ссылку ниже и нажми «Далее» (Find).\n"
    "3. Перед сохранением открой Subscription Details и выключи Remove Alerts. Иначе напоминаний не будет.\n"
    "4. Нажми «Сохранить».\n\n"
    "Ссылка личная, никому её не отправляй. Если она попала не туда, смени её кнопкой ниже.\n"
    "Календарь на телефоне обновляется сам, обычно с задержкой в несколько часов, и только пока включён компьютер, на котором работает бот."
)


def ios_keyboard():
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Сменить ссылку", callback_data="ios:ask")]]
    )


async def send_ios_link(message, token):
    link = html.escape(f"{ICS_BASE_URL}/cal/{token}.ics")
    await message.reply_text(
        f"{IOS_TEXT}\n\nТвоя ссылка (нажми, чтобы скопировать):\n<code>{link}</code>",
        parse_mode="HTML",
        reply_markup=ios_keyboard(),
    )


async def ios_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not ICS_BASE_URL:
        await update.effective_message.reply_text(
            "Подписка для iPhone пока не настроена."
        )
        return

    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.effective_message.reply_text("Сначала пройди регистрацию: /start")
        return

    token = await asyncio.to_thread(
        db.get_or_create_ics_token, update.effective_user.id
    )
    await send_ios_link(update.effective_message, token)


async def ios_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "ios:ask":
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton("Да, сменить", callback_data="ios:reset"),
            InlineKeyboardButton("Отмена", callback_data="ios:cancel"),
        ]])
        await query.message.reply_text(
            "Старая ссылка сразу перестанет работать, и подписку на iPhone "
            "придётся создать заново. Сменить?",
            reply_markup=markup,
        )
        return

    if query.data == "ios:cancel":
        await query.edit_message_text("Ссылка не изменена.")
        return

    token = await asyncio.to_thread(db.reset_ics_token, update.effective_user.id)
    await query.edit_message_text("Ссылка заменена. Новая в следующем сообщении.")
    await send_ios_link(query.message, token)

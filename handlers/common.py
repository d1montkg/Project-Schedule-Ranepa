import os

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import filters


load_dotenv()


ADMIN_ID = int(os.environ["ADMIN_ID"])
MENU_BUTTONS = filters.Regex("^(Синхронизировать|Статус|Напоминания)$")
text_only = filters.TEXT & ~filters.COMMAND & ~MENU_BUTTONS


def main_keyboard():
    return ReplyKeyboardMarkup(
        [["Синхронизировать", "Статус"]],
        resize_keyboard=True,
        is_persistent=True,
    )


def credentials_markup(detail):
    if not (detail or "").startswith("BadCredentials"):
        return None
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Изменить логин и пароль", callback_data="notify:credentials")
    ]])

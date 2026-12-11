import asyncio
import logging

import db
import sdo
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes


logger = logging.getLogger(__name__)


async def sdo_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.effective_message.reply_text("Сначала пройди регистрацию: /start")
        return
    try:
        with open(sdo.PALETTE_PATH, "rb") as palette:
            await update.effective_message.reply_photo(palette)
    except Exception:
        logger.warning("Палитра СДО не отправлена", exc_info=True)
    text, markup = sdo_menu(user)
    await update.effective_message.reply_text(text, reply_markup=markup)


def sdo_menu(user):
    color = sdo.user_color(user)
    if color:
        text = f"Дистанционные пары (СДО) выделены цветом: {sdo.color_label(color)}."
    else:
        text = "Дистанционные пары (СДО) не выделяются цветом."
    text += (
        "\nНа картинке выше палитра цветов событий Google Календаря. "
        "Цвет виден в Google Календаре. "
        f"В календаре iPhone цвет отдельных пар подписка передать не может, "
        f"поэтому у таких пар в названии появится значок {sdo.ICS_MARK}."
    )

    buttons = [
        InlineKeyboardButton(
            ("✓ " if color_id == color else "") + label,
            callback_data=f"sdo:color:{key}",
        )
        for key, (label, color_id, _) in sdo.COLORS.items()
    ]
    keyboard = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    if color:
        keyboard.append([InlineKeyboardButton("Не выделять", callback_data="sdo:off")])
    return text, InlineKeyboardMarkup(keyboard)


async def sdo_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    user = await asyncio.to_thread(db.get_user, user_id)
    if user is None:
        await query.edit_message_text("Сначала пройди регистрацию: /start")
        return

    parts = query.data.split(":")
    if parts[1] == "off":
        color = ""
    elif parts[1] == "color":
        preset = sdo.COLORS.get(parts[2])
        if preset is None:
            return
        color = preset[1]
    else:
        return

    await asyncio.to_thread(db.save_sdo_color, user_id, color)
    user = await asyncio.to_thread(db.get_user, user_id)
    text, markup = sdo_menu(user)
    text += "\n\nПрименю при ближайшей синхронизации (до 2 часов). Чтобы сразу, нажми /sync."
    try:
        await query.edit_message_text(text, reply_markup=markup)
    except BadRequest:
        pass

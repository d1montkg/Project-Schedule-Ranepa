import asyncio
import functools
import google_auth
import logging
import os
import db
import reminders
import sdo

from dotenv import load_dotenv
from telegram import (
    BotCommand, Update, ReplyKeyboardMarkup, ReplyKeyboardRemove,
    InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ConversationHandler,
    MessageHandler, ContextTypes, filters,
)
from sync import run_sync, ensure_calendar, SyncError
from handlers.common import credentials_markup, main_keyboard, text_only
from handlers.delete_account import delete_ask, delete_button, delete_command
from handlers.errors import error_handler, errors_command
from handlers.ios import ios_button, ios_command
from handlers.jobs import admin_job, cleanup_errors_job, errors_job, notify_job
from handlers.sdo_dialog import sdo_button, sdo_command
from handlers.reminders_dialog import (
    reminders_button, reminders_command, reminders_conv,
)


load_dotenv()

logging.basicConfig(level=logging.INFO) 
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.INFO)
logger = logging.getLogger(__name__)

CONSENT, LOGIN, PASSWORD, GOOGLE, CHOICE, PASSWORD_CHOICE = range(6)


HELP_TEXT = (
    "Что я умею:\n"
    "/sync: обновить расписание в календаре сейчас\n"
    "/status: результат последней синхронизации\n"
    "/reminders: настроить напоминания\n"
    "/sdo: выделить дистанционные пары (СДО) цветом\n"
    "/start: регистрация или переподключение Google\n"
    "/account: изменить логин, пароль или Google\n"
    "/ios: ссылка для подписки в календаре iPhone\n"
    "/delete: стереть меня из бота\n"
    "/cancel: отменить текущий ввод\n\n"
    "Расписание обновляется само каждые 2 часа, пока включён компьютер, на котором работает бот. Сам бот (кнопки, команды, уведомления) отвечает только когда он запущен. Если бот не отвечает, расписание в календаре всё равно обновится, как только компьютер включат."
)

COMMANDS = [
    BotCommand("sync", "Обновить расписание сейчас"),
    BotCommand("status", "Результат последней синхронизации"),
    BotCommand("reminders", "Настроить напоминания"),
    BotCommand("sdo", "Выделить пары СДО цветом"),
    BotCommand("ios", "Подписка для календаря iPhone"),
    BotCommand("help", "Список команд"),
    BotCommand("start", "Регистрация или переподключение"),
    BotCommand("account", "Логин, пароль, Google"),
    BotCommand("delete", "Стереть меня из бота"),
    BotCommand("cancel", "Отменить текущий ввод"),
]


STATUS_TEXTS = {
    "ok": "Расписание обновлено.",
    "partial": "Часть пар обработать не удалось. Попробую снова при следующей синхронизации.",
    "error": "Сайт или сервис сейчас недоступны. Попробую снова при следующей синхронизации.",
    "user_error": (
        "Синхронизация не выполнена. Проверь логин и пароль от ЛК "
        "или переподключи Google: /account"
    ),
}

OK_DETAIL_TEXTS = {
    "empty": "Ближайших пар нет. Когда они появятся, добавлю их в календарь.",
    "empty_pending": (
        "Сайт вернул пустое расписание. Календарь не менял: "
        "если пустым оно останется и при следующих проверках, очищу его."
    ),
}


def fix_keyboard(with_password=False):
    row = [InlineKeyboardButton("Изменить логин", callback_data="fix:login")]
    if with_password:
        row.append(InlineKeyboardButton("Изменить пароль", callback_data="fix:password"))
    return InlineKeyboardMarkup([row])


def password_choice_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Оставить текущий пароль", callback_data="pw:keep"),
        InlineKeyboardButton("Ввести новый пароль", callback_data="pw:new"),
    ]])


def account_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Изменить логин", callback_data="reg:login"),
            InlineKeyboardButton("Изменить пароль", callback_data="reg:password"),
        ],
        [InlineKeyboardButton("Изменить логин и пароль", callback_data="reg:credentials")],
        [InlineKeyboardButton("Переподключить Google", callback_data="reg:google")],
        [InlineKeyboardButton("Стереть меня", callback_data="delete:ask")],
        [InlineKeyboardButton("Ничего не менять", callback_data="reg:keep")],
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is not None:
        await update.message.reply_text(
            f"Ты уже зарегистрирован, логин ЛК: {user['login']}.\n"
            "Что хочешь изменить?",
            reply_markup=account_keyboard(),
        )
        return CHOICE

    keyboard = [["Согласен", "Не согласен"]]
    await update.message.reply_text(
        "Я храню твой логин и пароль от ЛК (пароль в зашифрованном виде), "
        "чтобы обновлять расписание",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True),
    )
    return CONSENT


async def account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.message.reply_text("Сначала пройди регистрацию: /start")
        return ConversationHandler.END
    await update.message.reply_text(
        f"Логин ЛК: {user['login']}.\nЧто хочешь изменить?",
        reply_markup=account_keyboard(),
    )
    return CHOICE


async def start_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]
    if action == "keep":
        await query.edit_message_text("Хорошо, ничего не меняю.")
        return ConversationHandler.END

    context.user_data["mode"] = action
    await query.edit_message_reply_markup(reply_markup=None)
    if action == "login":
        await query.message.reply_text("Введи новый логин от ЛК:")
        return LOGIN
    if action == "password":
        await query.message.reply_text("Введи новый пароль от ЛК:")
        return PASSWORD
    if action == "credentials":
        await query.message.reply_text("Введи новый логин от ЛК:")
        return LOGIN

    await send_google_link(query.message, context)
    return GOOGLE


async def consent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.text != "Согласен":
        await update.message.reply_text(
            "Без согласия не могу продолжить", reply_markup=ReplyKeyboardRemove()
        )
        return ConversationHandler.END
    await update.message.reply_text(
        "Введи логин от ЛК:", reply_markup=ReplyKeyboardRemove()
    )
    return LOGIN


async def save_existing(
    update, context, done_text, login=None, password=None, message=None
):
    message = message or update.message
    user_id = update.effective_user.id
    existing = await asyncio.to_thread(db.get_user, user_id)
    if existing is None:
        context.user_data.clear()
        await message.reply_text("Не нашёл твою запись. Пройди регистрацию: /start")
        return ConversationHandler.END

    google_token = await asyncio.to_thread(db.decrypt_google_token, existing)
    login = login or existing["login"]
    password = password or await asyncio.to_thread(db.get_password, user_id)

    if not google_token:
        context.user_data["login"] = login
        context.user_data["password"] = password
        context.user_data["mode"] = "new"
        await send_google_link(message, context, login=login)
        return GOOGLE

    await asyncio.to_thread(
        db.save_user, user_id, login, password, google_token, existing["calendar_id"]
    )
    context.user_data.clear()
    await message.reply_text(
        f"{done_text} Проверить можно командой /sync.", reply_markup=main_keyboard()
    )
    return ConversationHandler.END


async def get_login(update: Update, context: ContextTypes.DEFAULT_TYPE):
    login = update.message.text
    if context.user_data.get("mode") == "login":
        context.user_data["login"] = login
        await update.message.reply_text(
            f"Логин: {login}\n"
            "Пароль пока прежний. Если это другой аккаунт ЛК, пароль, скорее всего, "
            "тоже другой. Что сделать?",
            reply_markup=password_choice_keyboard(),
        )
        return PASSWORD_CHOICE
    context.user_data["login"] = login

    if context.user_data.get("mode") == "credentials":
        await update.message.reply_text(
            f"Логин: {login}\nВведи новый пароль:", reply_markup=fix_keyboard()
        )
        return PASSWORD

    if context.user_data.get("flow") is not None:
        await update.message.reply_text(
            f"Логин обновлён: {login}. Пришли адрес из браузера, как раньше.",
            reply_markup=fix_keyboard(with_password=True),
        )
        return GOOGLE

    await update.message.reply_text(
        f"Логин: {login}\nВведи пароль:", reply_markup=fix_keyboard()
    )
    return PASSWORD


async def send_google_link(message, context, login=None):
    flow, url, state = google_auth.start_auth()
    context.user_data["flow"] = flow
    context.user_data["state"] = state

    prefix = ""
    markup = None
    if login is not None:
        prefix = f"Логин ЛК: {login}. Если ошибся, поправь кнопками ниже.\n\n"
        markup = fix_keyboard(with_password=True)

    await message.reply_text(
        prefix +
        "Теперь подключим Google Calendar.\n"
        "1. Открой ссылку из следующего сообщения и выбери свой аккаунт.\n"
        "2. Если Google пишет, что приложение не проверено: «Дополнительные настройки» → "
        "«Перейти на страницу RANEPA Schedule (небезопасно)». Это личный проект, проверку Google он не "
        "проходил. Пароль от Google бот не получает. Он создаст в твоём аккаунте отдельный календарь «РАНХиГС» и будет добавлять в него пары. Остальные твои календари и события бот не трогает.\n"
        "3. Нажми «Продолжить».\n"
        "4. Браузер покажет ошибку открытия страницы localhost. Так и должно "
        "быть. Скопируй весь адрес из адресной строки и пришли мне.",
        reply_markup=markup,
    )
    await message.reply_text(url)


async def get_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["password"] = update.message.text
    await update.message.delete()

    if context.user_data.get("mode") == "password":
        return await save_existing(
            update, context, "Пароль обновлён.", password=context.user_data["password"]
        )

    if context.user_data.get("mode") == "credentials":
        return await save_existing(
            update,
            context,
            "Логин и пароль обновлены.",
            login=context.user_data["login"],
            password=context.user_data["password"],
        )

    if context.user_data.get("flow") is not None:
        await update.message.reply_text(
            "Пароль обновлён. Пришли адрес из браузера, как раньше.",
            reply_markup=fix_keyboard(with_password=True),
        )
        return GOOGLE

    await send_google_link(update.message, context, login=context.user_data["login"])
    return GOOGLE


async def fix_login(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text("Введи логин от ЛК заново:")
    return LOGIN


async def fix_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text("Введи пароль от ЛК заново:")
    return PASSWORD


async def password_keep(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_reply_markup(reply_markup=None)
    login = context.user_data.get("login")
    if login is None:
        context.user_data.clear()
        await query.message.reply_text("Попытка потерялась. Начни заново: /account")
        return ConversationHandler.END
    return await save_existing(
        update, context, "Логин обновлён.", login=login, message=query.message
    )


async def password_new(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_reply_markup(reply_markup=None)
    if context.user_data.get("login") is None:
        context.user_data.clear()
        await query.message.reply_text("Попытка потерялась. Начни заново: /account")
        return ConversationHandler.END
    context.user_data["mode"] = "credentials"
    await query.message.reply_text("Введи новый пароль от ЛК:")
    return PASSWORD


async def password_choice_hint(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Нажми одну из кнопок выше или отправь /cancel.")
    return PASSWORD_CHOICE


async def get_google(update: Update, context: ContextTypes.DEFAULT_TYPE):
    flow = context.user_data.get("flow")
    state = context.user_data.get("state")
    if flow is None:
        await update.message.reply_text(
            "Попытка подключения потерялась. Начни заново: /start"
        )
        return ConversationHandler.END

    try:
        refresh_token = await asyncio.to_thread(
            google_auth.finish_auth, flow, state, update.message.text
        )
    except google_auth.AuthError as e:
        await update.message.reply_text(str(e))
        return GOOGLE

    await update.message.delete()
    user_id = update.effective_user.id
    existing = await asyncio.to_thread(db.get_user, user_id)
    old_calendar_id = existing["calendar_id"] if existing else None

    if context.user_data.get("mode") == "google" and existing:
        login = existing["login"]
        password = await asyncio.to_thread(db.get_password, user_id)
    else:
        login = context.user_data["login"]
        password = context.user_data["password"]

    try:
        calendar_id = await asyncio.to_thread(
            ensure_calendar, refresh_token, old_calendar_id
        )
    except SyncError as e:
        logger.warning(
            "Календарь не подготовлен для %s: %s: %s",
            user_id, type(e).__name__, e.detail,
        )
        context.user_data.clear()
        await update.message.reply_text(
            "Google подключён, но календарь создать не получилось. "
            "Обычно это временный сбой, попробуй ещё раз немного позже: /start"
        )
        return ConversationHandler.END

    await asyncio.to_thread(
        db.save_user,
        user_id,
        login,
        password,
        refresh_token,
        calendar_id,
    )
    context.user_data.clear()
    await update.message.reply_text(
        "Готово, календарь подключён.\n\n" + HELP_TEXT,
        reply_markup=main_keyboard(),
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    markup = main_keyboard() if user else ReplyKeyboardRemove()
    await update.message.reply_text("Отменено.", reply_markup=markup)
    return ConversationHandler.END


async def notify_credentials(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await query.message.reply_text("Сначала пройди регистрацию: /start")
        return ConversationHandler.END

    context.user_data["mode"] = "credentials"
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text("Введи новый логин от ЛК:")
    return LOGIN


conv = ConversationHandler(
    entry_points=[
        CommandHandler("start", start),
        CommandHandler("account", account),
        CallbackQueryHandler(notify_credentials, pattern="^notify:credentials$"),
    ],
    states={
        CHOICE: [
            CallbackQueryHandler(
                start_choice, pattern="^reg:(login|password|credentials|google|keep)$"
            ),
            CallbackQueryHandler(delete_ask, pattern="^delete:ask$"),
        ],
        CONSENT: [MessageHandler(text_only, consent)],
        LOGIN: [MessageHandler(text_only, get_login)],
        PASSWORD: [
            MessageHandler(text_only, get_password),
            CallbackQueryHandler(fix_login, pattern="^fix:login$"),
        ],
        PASSWORD_CHOICE: [
            CallbackQueryHandler(password_keep, pattern="^pw:keep$"),
            CallbackQueryHandler(password_new, pattern="^pw:new$"),
            MessageHandler(text_only, password_choice_hint),
        ],
        GOOGLE: [
            MessageHandler(text_only, get_google),
            CallbackQueryHandler(fix_login, pattern="^fix:login$"),
            CallbackQueryHandler(fix_password, pattern="^fix:password$"),
        ],
    },
    fallbacks=[CommandHandler("cancel", cancel)],
    allow_reentry=True,
)


async def sync(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = db.get_user(user_id)
    if user is None:
        await update.effective_message.reply_text("Сначала пройди регистрацию: /start")
        return

    await update.effective_message.reply_text("Синхронизирую, подожди немного...")

    try:
        password = db.get_password(user_id)
        google_token = db.decrypt_google_token(user)
        enabled, minutes = reminders.user_settings(user)
        status, message, detail = await asyncio.to_thread(
            run_sync, user["login"], password, google_token,
            user["calendar_id"], enabled, minutes,
            on_lessons=functools.partial(
                db.store_lessons, user_id, count_empty=False
            ),
            purge=bool(user["purge_calendar"]),
            on_purged=functools.partial(db.clear_purge, user_id),
            sdo_color=sdo.user_color(user),
        )
        error = None if status == "ok" else message
        try:
            await asyncio.to_thread(
                db.save_sync_result, user["telegram_id"], status, error, detail
            )
            if status == "user_error":
                await asyncio.to_thread(db.mark_notified, user["telegram_id"])

        except Exception:
            logger.exception("Не записался результат синхронизации для %s", user_id)

        await update.effective_message.reply_text(
            str(message), reply_markup=credentials_markup(detail)
        )

    except db.UserNotFound:
        await update.effective_message.reply_text("Не нашёл твою запись. Пройди регистрацию: /start")

    except Exception:
        logger.exception("Sync failed for user %s", user_id)
        await update.effective_message.reply_text(
            "Не получилось синхронизировать. Календарь не изменён."
        )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await asyncio.to_thread(db.get_user, update.effective_user.id)
    if user is None:
        await update.effective_message.reply_text("Сначала пройди регистрацию: /start")
        return

    if user["last_status"] is None:
        await update.effective_message.reply_text(
            "Синхронизаций пока не было. Запусти первую: /sync"
        )
        return

    text = STATUS_TEXTS.get(user["last_status"], "Статус неизвестен.")
    if user["last_status"] == "ok":
        text = OK_DETAIL_TEXTS.get(user["last_error_detail"], text)
    if user["last_sync_at"]:
        text += f"\n\nПоследняя попытка: {user['last_sync_at']} (МСК)"
    await update.effective_message.reply_text(text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(HELP_TEXT, reply_markup=main_keyboard())


async def post_init(app):
    try:
        await app.bot.set_my_commands(COMMANDS)
    except Exception:
        logger.exception("Не удалось обновить список команд")


def main():
    db.init_db()

    app = (
        Application.builder()
        .token(os.environ["BOT_TOKEN"])
        .connect_timeout(20)
        .read_timeout(20)
        .write_timeout(20)
        .pool_timeout(20)
        .get_updates_connect_timeout(20)
        .get_updates_read_timeout(20)
        .post_init(post_init)
        .build()
    )
    app.add_handler(conv)
    app.add_handler(CommandHandler("sync", sync))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.Regex("^Синхронизировать$"), sync))
    app.add_handler(MessageHandler(filters.Regex("^Статус$"), status_command))
    app.add_handler(MessageHandler(filters.Regex("^Напоминания$"), reminders_command))
    app.add_handler(reminders_conv)
    app.add_handler(CommandHandler("reminders", reminders_command))
    app.add_handler(
        CallbackQueryHandler(reminders_button, pattern="^rem:(toggle|preset:.+)$")
    )
    app.add_handler(CommandHandler("sdo", sdo_command))
    app.add_handler(
        CallbackQueryHandler(sdo_button, pattern="^sdo:(off|color:.+)$")
    )
    app.add_handler(CommandHandler("ios", ios_command))
    app.add_handler(
        CallbackQueryHandler(ios_button, pattern="^ios:(ask|reset|cancel)$")
    )
    app.add_handler(CommandHandler("delete", delete_command))
    app.add_handler(
        CallbackQueryHandler(delete_button, pattern="^delete:(confirm|cancel)$")
    )
    app.add_handler(CommandHandler("errors", errors_command))
    app.add_error_handler(error_handler)
    app.job_queue.run_repeating(notify_job, interval=600, first=30)
    app.job_queue.run_repeating(admin_job, interval=600, first=20)
    app.job_queue.run_repeating(errors_job, interval=1800, first=60)
    app.job_queue.run_repeating(cleanup_errors_job, interval=86400, first=120)

    app.run_polling(bootstrap_retries=-1)


if __name__ == "__main__":
    main()

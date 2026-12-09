"""The bot's public profile: name, About, Description and command menu.

Telegram shows these outside any chat: the name and About on the bot's
profile and in shared links, the Description in an empty chat ("What can
this bot do?"), and the commands in the "/" menu. They are set from here on
every start, per language (Telegram picks one by the user's app language;
the default, Uzbek, covers everyone else), so a new bot token gets the whole
profile without a trip to BotFather. Only the profile picture and the
description picture still have to be uploaded there (see docs/brand/README.md).

Each piece is read back first and written only when it differs: Telegram
rate-limits these calls, and the bot restarts on every deploy.

A language picked with ``/language`` wins over the app language, so that
chat gets its own "/" menu in it (``set_chat_commands``), Uzbek in Cyrillic
included, which Telegram has no app language for.
"""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeChat

logger = logging.getLogger("app.bot")

#: Telegram's limits for each field.
NAME_LIMIT = 64
SHORT_DESCRIPTION_LIMIT = 120
DESCRIPTION_LIMIT = 512
COMMAND_DESCRIPTION_LIMIT = 256

NAME = "YolLab"

#: The texts Telegram shows when the user's app language has none of its own
#: (``language_code`` left out), like ``normalize_language`` falls back to Uzbek.
DEFAULT_LANGUAGE = "uz"
#: Telegram app languages with a profile of their own. The bot speaks one more,
#: ``kiril``, which only ``/language`` selects (``COMMANDS`` covers it too).
LANGUAGES = ("uz", "ru", "en")

#: Shown on the bot's profile and when the bot is shared ("About" in BotFather).
SHORT_DESCRIPTIONS = {
    "uz": "YolLab — AI yordamida ishga olish. Arizalar, suhbatlar va bildirishnomalar Telegramda.",
    "ru": "YolLab — найм с помощью ИИ. Заявки, собеседования и уведомления прямо в Telegram.",
    "en": "YolLab — AI-assisted hiring. Applications, interviews and notifications right in Telegram.",
}

#: Shown in an empty chat, above the Start button ("Description" in BotFather).
#: The way to connect matches the ``welcome`` text in texts.py.
DESCRIPTIONS = {
    "uz": (
        "YolLab — kompaniyalar va nomzodlar uchun AI yordamidagi ishga olish platformasi.\n\n"
        "HR uchun: yangi arizalar, rezyumening AI tahlili, holatni o'zgartirish, suhbat belgilash "
        "va statistika — hammasi botda.\n"
        "Nomzod uchun: arizangiz holati va suhbatlar haqida xabarlar.\n\n"
        "Boshlash uchun saytda akkauntingizni ulang: Sozlamalar → Telegram (HR) yoki "
        "Profil → Telegram (nomzod)."
    ),
    "ru": (
        "YolLab — платформа найма с ИИ для компаний и кандидатов.\n\n"
        "Для HR: новые заявки, анализ резюме ИИ, смена статуса, назначение собеседований "
        "и статистика — прямо в боте.\n"
        "Для кандидатов: уведомления о статусе заявки и собеседованиях.\n\n"
        "Чтобы начать, подключите аккаунт на сайте: Настройки → Telegram (HR) или "
        "Профиль → Telegram (кандидат)."
    ),
    "en": (
        "YolLab is an AI-assisted hiring platform for companies and candidates.\n\n"
        "For HR: new applications, AI resume analysis, status changes, interview scheduling "
        "and stats, right in the bot.\n"
        "For candidates: updates on your application status and interviews.\n\n"
        "To start, connect your account on the website: Settings → Telegram (HR) or "
        "Profile → Telegram (candidate)."
    ),
}

#: The "/" menu, in this order. Every command has a handler in handlers.py.
COMMANDS = {
    "uz": {
        "start": "Bosh menyu",
        "applications": "Arizalar",
        "new": "Yangi arizalar (HR)",
        "jobs": "Vakansiyalar (HR)",
        "interviews": "Suhbatlar (HR)",
        "stats": "Statistika (HR)",
        "settings": "Bildirishnoma sozlamalari",
        "language": "Bot tili",
        "status": "Ulangan akkauntlar",
        "unlink": "Akkauntni uzish",
        "help": "Yordam",
    },
    "ru": {
        "start": "Главное меню",
        "applications": "Заявки",
        "new": "Новые заявки (HR)",
        "jobs": "Вакансии (HR)",
        "interviews": "Собеседования (HR)",
        "stats": "Статистика (HR)",
        "settings": "Настройки уведомлений",
        "language": "Язык бота",
        "status": "Подключённые аккаунты",
        "unlink": "Отключить аккаунт",
        "help": "Помощь",
    },
    "en": {
        "start": "Main menu",
        "applications": "Applications",
        "new": "New applications (HR)",
        "jobs": "Jobs (HR)",
        "interviews": "Interviews (HR)",
        "stats": "Statistics (HR)",
        "settings": "Notification settings",
        "language": "Bot language",
        "status": "Connected accounts",
        "unlink": "Disconnect account",
        "help": "Help",
    },
    "kiril": {
        "start": "Бош меню",
        "applications": "Аризалар",
        "new": "Янги аризалар (HR)",
        "jobs": "Вакансиялар (HR)",
        "interviews": "Суҳбатлар (HR)",
        "stats": "Статистика (HR)",
        "settings": "Билдиришнома созламалари",
        "language": "Бот тили",
        "status": "Уланган аккаунтлар",
        "unlink": "Аккаунтни узиш",
        "help": "Ёрдам",
    },
}


def commands(language: str) -> list[BotCommand]:
    return [BotCommand(command=name, description=text) for name, text in COMMANDS[language].items()]


async def configure_profile(bot: Bot) -> None:
    """Bring the name, About, Description and commands in line with this module.

    Every piece is separate: one that fails (rate limit, network) is logged
    and the others still go through. The bot starts either way.
    """
    await _step("name", None, _sync_name, bot)
    # The default (None) first, then each language.
    for code, language in [(None, DEFAULT_LANGUAGE)] + [(code, code) for code in LANGUAGES]:
        await _step("about", code, _sync_about, bot, code, SHORT_DESCRIPTIONS[language])
        await _step("description", code, _sync_description, bot, code, DESCRIPTIONS[language])
        await _step("commands", code, _sync_commands, bot, code, commands(language))


async def set_chat_commands(bot: Bot, chat_id: int, language: str) -> bool:
    """Show one chat's "/" menu in the language picked there with ``/language``.

    Returns whether Telegram took it; a failure only leaves the menu in the
    app language, so it is logged and the language change still stands.
    """
    try:
        await bot.set_my_commands(commands(language), scope=BotCommandScopeChat(chat_id=chat_id))
    except TelegramAPIError as exc:
        logger.warning("Could not set the chat's command menu (%s): %s", language, exc)
        return False
    return True


async def _step(what: str, code: str | None, sync, *args) -> None:
    try:
        if await sync(*args):
            logger.info("Bot %s updated (%s)", what, code or "default")
    except TelegramAPIError as exc:
        logger.warning("Could not update the bot %s (%s): %s", what, code or "default", exc)


async def _sync_name(bot: Bot) -> bool:
    if (await bot.get_my_name()).name == NAME:
        return False
    await bot.set_my_name(name=NAME)
    return True


async def _sync_about(bot: Bot, code: str | None, text: str) -> bool:
    if (await bot.get_my_short_description(language_code=code)).short_description == text:
        return False
    await bot.set_my_short_description(short_description=text, language_code=code)
    return True


async def _sync_description(bot: Bot, code: str | None, text: str) -> bool:
    if (await bot.get_my_description(language_code=code)).description == text:
        return False
    await bot.set_my_description(description=text, language_code=code)
    return True


async def _sync_commands(bot: Bot, code: str | None, wanted: list[BotCommand]) -> bool:
    current = await bot.get_my_commands(language_code=code)
    if [(c.command, c.description) for c in current] == [(c.command, c.description) for c in wanted]:
        return False
    await bot.set_my_commands(wanted, language_code=code)
    return True

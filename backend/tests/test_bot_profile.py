"""The bot's public profile (name, About, Description, commands) set on start."""

import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import BotCommand, BotDescription, BotName, BotShortDescription

from app.bot import profile
from app.bot.texts import TEXTS
from app.services.telegram.linking import SUPPORTED_LANGUAGES

HANDLERS = (Path(profile.__file__).parent / "handlers.py").read_text(encoding="utf-8")


# --- The texts ----------------------------------------------------------------------------


def test_every_bot_language_has_a_full_profile():
    # Telegram app languages get a profile; kiril has no app language, but a
    # chat that picks it with /language gets the "/" menu in it.
    assert set(profile.LANGUAGES) == set(SUPPORTED_LANGUAGES) - {"kiril"}
    assert profile.DEFAULT_LANGUAGE in profile.LANGUAGES
    for texts in (profile.SHORT_DESCRIPTIONS, profile.DESCRIPTIONS):
        assert set(texts) == set(profile.LANGUAGES)
    assert set(profile.COMMANDS) == set(SUPPORTED_LANGUAGES)


def test_texts_fit_telegram_limits():
    assert 0 < len(profile.NAME) <= profile.NAME_LIMIT
    for language in profile.LANGUAGES:
        assert 0 < len(profile.SHORT_DESCRIPTIONS[language]) <= profile.SHORT_DESCRIPTION_LIMIT
        assert 0 < len(profile.DESCRIPTIONS[language]) <= profile.DESCRIPTION_LIMIT
    for language in profile.COMMANDS:
        for name, text in profile.COMMANDS[language].items():
            assert re.fullmatch(r"[a-z0-9_]{1,32}", name)
            assert 0 < len(text) <= profile.COMMAND_DESCRIPTION_LIMIT


def test_every_language_lists_the_same_commands_and_each_has_a_handler():
    names = list(profile.COMMANDS[profile.DEFAULT_LANGUAGE])
    for language in profile.COMMANDS:
        assert list(profile.COMMANDS[language]) == names
    for name in names:
        handled = "CommandStart()" in HANDLERS if name == "start" else f'Command("{name}")' in HANDLERS
        assert handled, f"/{name} is in the menu but has no handler"


def test_description_says_how_to_connect_like_the_welcome_text():
    for language, where in (
        ("uz", "Sozlamalar → Telegram"),
        ("ru", "Настройки → Telegram"),
        ("en", "Settings → Telegram"),
    ):
        assert where in profile.DESCRIPTIONS[language]
        assert where in TEXTS[language]["welcome"]


# --- Applying them ------------------------------------------------------------------------


def _bot(*, current: dict | None = None) -> AsyncMock:
    """A bot whose profile reads ``current`` (language code -> texts); empty by default."""
    current = current or {}

    def texts(code):
        return current.get(code, {})

    bot = AsyncMock()
    bot.get_my_name.side_effect = lambda **_: BotName(name=current.get("name", ""))
    bot.get_my_short_description.side_effect = lambda language_code=None: BotShortDescription(
        short_description=texts(language_code).get("about", "")
    )
    bot.get_my_description.side_effect = lambda language_code=None: BotDescription(
        description=texts(language_code).get("description", "")
    )
    bot.get_my_commands.side_effect = lambda language_code=None: texts(language_code).get("commands", [])
    return bot


def _calls(mock, field):
    return {call.kwargs.get("language_code"): call.kwargs[field] for call in mock.await_args_list}


def test_an_empty_profile_gets_everything_in_every_language():
    bot = _bot()
    asyncio.run(profile.configure_profile(bot))

    bot.set_my_name.assert_awaited_once_with(name="YolLab")
    codes = {None, "uz", "ru", "en"}
    about = _calls(bot.set_my_short_description, "short_description")
    assert set(about) == codes
    assert about[None] == about["uz"] == profile.SHORT_DESCRIPTIONS["uz"]
    assert about["ru"] == profile.SHORT_DESCRIPTIONS["ru"]
    description = _calls(bot.set_my_description, "description")
    assert set(description) == codes
    assert description["en"] == profile.DESCRIPTIONS["en"]
    commands = {call.kwargs["language_code"]: call.args[0] for call in bot.set_my_commands.await_args_list}
    assert set(commands) == codes
    assert [(c.command, c.description) for c in commands["ru"]][0] == ("start", "Главное меню")
    assert commands[None] == profile.commands("uz")


def test_an_up_to_date_profile_is_not_written_again():
    current = {"name": profile.NAME}
    for code, language in [(None, "uz"), ("uz", "uz"), ("ru", "ru"), ("en", "en")]:
        current[code] = {
            "about": profile.SHORT_DESCRIPTIONS[language],
            "description": profile.DESCRIPTIONS[language],
            "commands": profile.commands(language),
        }
    bot = _bot(current=current)
    asyncio.run(profile.configure_profile(bot))

    for setter in (bot.set_my_name, bot.set_my_short_description, bot.set_my_description, bot.set_my_commands):
        setter.assert_not_awaited()


def test_only_the_stale_pieces_are_written():
    current = {"name": profile.NAME, "ru": {"commands": [BotCommand(command="start", description="Start / Boshlash")]}}
    bot = _bot(current=current)
    asyncio.run(profile.configure_profile(bot))

    bot.set_my_name.assert_not_awaited()
    assert "ru" in {call.kwargs["language_code"] for call in bot.set_my_commands.await_args_list}


@pytest.mark.parametrize("failing", ["get_my_name", "set_my_description"])
def test_a_failing_call_does_not_stop_the_rest(failing):
    bot = _bot()
    getattr(bot, failing).side_effect = TelegramNetworkError(method=AsyncMock(), message="offline")
    asyncio.run(profile.configure_profile(bot))

    assert len(bot.set_my_short_description.await_args_list) == 4
    assert len(bot.set_my_commands.await_args_list) == 4

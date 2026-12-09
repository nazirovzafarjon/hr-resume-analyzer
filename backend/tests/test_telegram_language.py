"""/language: the bot language a Telegram user picks, Uzbek Cyrillic included."""

import asyncio
import re
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import BotCommandScopeChat

from app.bot import actions, handlers, profile
from app.bot.texts import (
    HR_ACTION_LABELS,
    HR_STATUS_LABELS,
    LANGUAGE_NAMES,
    STATUS_LABELS,
    TEXTS,
    TIMELINE_LABELS,
    WEEKDAYS,
    t,
)
from app.core.database import SessionLocal
from app.models.telegram_link import TelegramLink, TelegramUserPreference
from app.services.telegram import linking
from tests.test_telegram_hr_notifications import HR_TG, _link_hr, _profile

STRANGER_TG = 777_000_333


def _languages(db) -> dict[int, str]:
    return {row.telegram_user_id: row.language for row in db.query(TelegramUserPreference).all()}


def _callbacks(reply) -> list[str]:
    return [button["callback_data"] for row in reply.buttons for button in row if "callback_data" in button]


# --- Storing the choice ---------------------------------------------------------------


def test_a_choice_is_stored_once_and_moves_the_links_with_it(user):
    _link_hr(user["id"])
    with SessionLocal() as db:
        assert linking.chosen_language(db, HR_TG) is None
        linking.choose_language(db, HR_TG, "kiril")
        linking.choose_language(db, HR_TG, "en")  # a second pick replaces the first
    with SessionLocal() as db:
        assert _languages(db) == {HR_TG: "en"}
        assert linking.chosen_language(db, HR_TG) == "en"
        # Notifications are sent in the link's language: it follows at once.
        assert db.query(TelegramLink).one().language == "en"


def test_someone_without_a_linked_account_can_pick_a_language():
    with SessionLocal() as db:
        linking.choose_language(db, STRANGER_TG, "ru")
    with SessionLocal() as db:
        assert linking.chosen_language(db, STRANGER_TG) == "ru"


@pytest.mark.parametrize("language", ["de", "", "uz-Cyrl", "KIRIL", "x" * 50])
def test_only_the_bots_languages_can_be_stored(language):
    with SessionLocal() as db, pytest.raises(ValueError):
        linking.choose_language(db, STRANGER_TG, language)
    with SessionLocal() as db:
        assert _languages(db) == {}


def test_visits_keep_the_picked_language_on_the_links(user):
    """``touch`` gets the picked language from the bot, not the app's (``uz`` here)."""
    _link_hr(user["id"])
    with SessionLocal() as db:
        linking.choose_language(db, HR_TG, "kiril")
        linking.touch(db, HR_TG, HR_TG, "kiril")
    with SessionLocal() as db:
        assert db.query(TelegramLink).one().language == "kiril"


# --- The screens ----------------------------------------------------------------------


def test_the_picker_lists_four_languages_and_ticks_the_current_one():
    reply = actions.language_page(_profile(STRANGER_TG, language_code="ru"), "hr")
    assert reply.text == t("ru", "language_pick")
    choices = [button for row in reply.buttons[:-1] for button in row]
    assert [button["callback_data"] for button in choices] == ["lang:uz:hr", "lang:kiril:hr", "lang:ru:hr", "lang:en:hr"]
    assert [button["text"] for button in choices] == [
        LANGUAGE_NAMES["uz"],
        LANGUAGE_NAMES["kiril"],
        "✅ " + LANGUAGE_NAMES["ru"],
        LANGUAGE_NAMES["en"],
    ]
    assert _callbacks(reply)[-1] == "home:hr"


def test_the_picker_ignores_an_unknown_origin():
    reply = actions.language_page(_profile(STRANGER_TG), "admin")
    assert "lang:uz" in _callbacks(reply) and _callbacks(reply)[-1] == "home:"


def test_picking_answers_in_the_new_language(user):
    _link_hr(user["id"])
    reply, chosen = actions.choose_language(_profile(), "kiril", "hr")
    assert chosen == "kiril"
    assert reply.text == "✅ Бот тили: <b>🇺🇿 Ўзбекча</b>"
    assert _callbacks(reply) == ["lang:open:hr", "home:hr"]
    assert reply.buttons[-1][0]["text"] == TEXTS["kiril"]["btn_home"]
    with SessionLocal() as db:
        assert linking.chosen_language(db, HR_TG) == "kiril"


@pytest.mark.parametrize("code", ["de", "open", "", "uz;drop"])
def test_a_forged_language_is_refused_and_nothing_is_stored(code):
    reply, chosen = actions.choose_language(_profile(STRANGER_TG), code)
    assert chosen is None
    assert reply.text == t("uz", "error")
    with SessionLocal() as db:
        assert _languages(db) == {}


def test_settings_offer_the_language_even_before_linking():
    reply = actions.settings_page(_profile(STRANGER_TG))
    assert "/start" in reply.text
    assert _callbacks(reply) == ["lang:open"]


# --- Through the handlers -------------------------------------------------------------


def _tg_user(language_code="uz"):
    return MagicMock(id=HR_TG, username="hr_tg", first_name="Hana", language_code=language_code)


def _query(data, language_code="uz"):
    query = MagicMock(data=data, from_user=_tg_user(language_code))
    query.answer = AsyncMock()
    query.bot = MagicMock(set_my_commands=AsyncMock())
    query.message.chat.id = HR_TG
    query.message.edit_text = AsyncMock()
    query.message.answer = AsyncMock()
    return query


def test_the_language_command_shows_the_picker():
    message = MagicMock(from_user=_tg_user("en"))
    message.chat.id = HR_TG
    message.answer = AsyncMock()
    asyncio.run(handlers.on_language(message))
    assert message.answer.await_args.args[0] == t("en", "language_pick")
    markup = message.answer.await_args.kwargs["reply_markup"]
    assert "lang:kiril" in [button.callback_data for row in markup.inline_keyboard for button in row]


def test_a_language_button_saves_it_and_sets_the_chat_menu(user):
    _link_hr(user["id"])
    query = _query("lang:ru:hr")
    asyncio.run(handlers.on_language_callback(query))

    assert query.message.edit_text.await_args.args[0] == "✅ Язык бота: <b>🇷🇺 Русский</b>"
    commands, = query.bot.set_my_commands.await_args.args
    assert commands == profile.commands("ru")
    assert query.bot.set_my_commands.await_args.kwargs["scope"] == BotCommandScopeChat(chat_id=HR_TG)
    with SessionLocal() as db:
        assert linking.chosen_language(db, HR_TG) == "ru"
        assert db.query(TelegramLink).one().language == "ru"


def test_the_settings_language_button_opens_the_picker():
    query = _query("lang:open:hr", language_code="en")
    asyncio.run(handlers.on_language_callback(query))
    assert query.message.edit_text.await_args.args[0] == t("en", "language_pick")
    query.bot.set_my_commands.assert_not_awaited()


@pytest.mark.parametrize("data", ["lang:", "lang:de", "lang:ru:hr:extra", "lang"])
def test_bad_language_buttons_change_nothing(data):
    query = _query(data)
    asyncio.run(handlers.on_language_callback(query))
    query.bot.set_my_commands.assert_not_awaited()
    query.answer.assert_awaited()
    with SessionLocal() as db:
        assert _languages(db) == {}


def test_a_failed_chat_menu_does_not_undo_the_choice():
    from aiogram.exceptions import TelegramNetworkError

    query = _query("lang:en")
    query.bot.set_my_commands.side_effect = TelegramNetworkError(method=MagicMock(), message="down")
    asyncio.run(handlers.on_language_callback(query))
    assert "Bot language" in query.message.edit_text.await_args.args[0]
    with SessionLocal() as db:
        assert linking.chosen_language(db, HR_TG) == "en"


# --- The middleware -------------------------------------------------------------------


def _through_middleware(chat_type="private", user_language="ru"):
    """Run a handler behind ``ChosenLanguage``; return the language it answers in."""
    seen = {}

    async def handler(event, data):
        seen["language"] = handlers._language(data["event_from_user"])
        seen["profile"] = await asyncio.to_thread(
            lambda: handlers._profile(MagicMock(chat=MagicMock(id=HR_TG)), data["event_from_user"])
        )

    data = {"event_from_user": _tg_user(user_language), "event_chat": MagicMock(type=chat_type)}
    asyncio.run(handlers.ChosenLanguage()(handler, MagicMock(), data))
    return seen


def test_the_picked_language_wins_over_the_app_language():
    with SessionLocal() as db:
        linking.choose_language(db, HR_TG, "kiril")
    seen = _through_middleware()
    assert seen["language"] == "kiril"
    # ... also inside the worker thread the actions run in.
    assert seen["profile"].language_code == "kiril"
    # ... and only while that update is handled.
    assert handlers._language(_tg_user("ru")) == "ru"


def test_without_a_choice_the_app_language_is_used():
    assert _through_middleware()["language"] == "ru"


def test_group_chats_are_not_looked_up(monkeypatch):
    lookups = []
    monkeypatch.setattr(handlers, "_load_chosen_language", lambda user_id: lookups.append(user_id))
    _through_middleware(chat_type="group")
    assert lookups == []


def test_a_failed_lookup_falls_back_to_the_app_language(monkeypatch):
    def broken(user_id):
        raise RuntimeError("database down")

    monkeypatch.setattr(handlers, "_load_chosen_language", broken)
    assert _through_middleware()["language"] == "ru"


# --- The Cyrillic texts ---------------------------------------------------------------

#: Kept in Latin script in the Cyrillic texts too, as in the CRM.
_LATIN_ALLOWED = re.compile(
    r"\{[^{}]*\}|<[^<>]+>|&[a-z]+;|https?://\S*|/[a-z_]+|"
    r"YolLab|Telegram|CRM|AI|HR|PDF|CV|Google Meet|Zoom|email|Email|Language"
)


def _kiril_tables():
    yield "TEXTS", TEXTS["uz"], TEXTS["kiril"]
    for name, table in (
        ("STATUS_LABELS", STATUS_LABELS),
        ("TIMELINE_LABELS", TIMELINE_LABELS),
        ("HR_STATUS_LABELS", HR_STATUS_LABELS),
        ("HR_ACTION_LABELS", HR_ACTION_LABELS),
    ):
        yield name, table["uz"], table["kiril"]


def test_cyrillic_texts_cover_every_key_with_the_same_placeholders_and_markup():
    for name, latin, cyrillic in _kiril_tables():
        assert set(cyrillic) == set(latin), name
        for key, text in latin.items():
            for pattern in (r"\{\w*\}", r"</?\w+>", r"/[a-z_]+"):
                assert re.findall(pattern, cyrillic[key]) == re.findall(pattern, text), (name, key)


def test_cyrillic_texts_have_no_latin_words_left():
    for name, _, cyrillic in _kiril_tables():
        for key, text in cyrillic.items():
            leftover = re.findall(r"[A-Za-z]+", _LATIN_ALLOWED.sub("", text))
            assert not leftover, (name, key, leftover)
    assert len(WEEKDAYS["kiril"]) == 7


def test_every_text_formats_in_cyrillic():
    params = {name: "x" for name in set(re.findall(r"\{(\w+)\}", " ".join(TEXTS["uz"].values())))}
    for key in TEXTS["kiril"]:
        assert t("kiril", key, **params)

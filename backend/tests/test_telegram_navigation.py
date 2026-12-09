"""Bot navigation: no screen is a dead end.

Every section opened from the home menu ends with a "Main menu" button,
deeper screens end with "back" and "Main menu" in one row, and a question
waiting for a typed answer has a cancel button (not only /cancel).
"""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest

from app.bot import actions, handlers
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.interview import Interview, InterviewStatus
from tests.test_telegram_hr_notifications import HR_TG, _add_application, _create_job, _link_hr, _profile
from tests.test_telegram_notifications import _apply, _link, _register_candidate

HOME = "🏠 Bosh menyu"
CANCEL_ROW = [[{"text": "‹ Bekor qilish", "callback_data": "nav:cancel"}]]


@pytest.fixture
def telegram_on(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_ENABLED", True)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "123:test-token")
    monkeypatch.setattr(settings, "TELEGRAM_BOT_USERNAME", "ra_test_bot")


@pytest.fixture
def hr(user, telegram_on):
    _link_hr(user["id"])
    return user


@pytest.fixture
def job(client, user):
    return _create_job(client, user["headers"])


def _callbacks(reply):
    return [button["callback_data"] for row in reply.buttons for button in row if "callback_data" in button]


def _last_row(reply):
    return [button.get("callback_data") for button in reply.buttons[-1]]


def _interview(application_id, hr_id):
    with SessionLocal() as db:
        interview = Interview(
            candidate_id=application_id,
            hr_id=hr_id,
            interviewer="Ali",
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=2),
            status=InterviewStatus.UPCOMING,
        )
        db.add(interview)
        db.commit()
        return interview.id


def _tg_user(language="uz"):
    return MagicMock(id=HR_TG, username="hr", first_name="Hana", language_code=language)


def _query(data):
    query = MagicMock(data=data, from_user=_tg_user())
    query.answer = AsyncMock()
    query.message.chat.id = HR_TG
    query.message.edit_text = AsyncMock()
    query.message.answer = AsyncMock()
    return query


def _message(text="/status"):
    message = MagicMock(from_user=_tg_user(), text=text)
    message.chat.id = HR_TG
    message.answer = AsyncMock()
    return message


def _state(waiting=None, data=None):
    state = MagicMock()
    state.get_state = AsyncMock(return_value=waiting)
    state.set_state = AsyncMock()
    state.update_data = AsyncMock()
    state.get_data = AsyncMock(return_value=data or {})
    return state


def _markup_callbacks(call):
    markup = call.kwargs["reply_markup"]
    return [button.callback_data for row in markup.inline_keyboard for button in row]


# --- sections of the home menu -----------------------------------------------------


@pytest.mark.parametrize(
    "screen",
    [
        lambda: actions.hr_list(_profile(), "all"),
        lambda: actions.hr_new_page(_profile()),
        lambda: actions.applications_entry(_profile()),
        lambda: actions.hr_jobs(_profile()),
        lambda: actions.hr_interviews(_profile(), "today"),
        lambda: actions.hr_stats(_profile(), "7d"),
    ],
    ids=["applications", "new", "applications-command", "jobs", "interviews", "stats"],
)
def test_hr_sections_end_with_the_main_menu(hr, job, screen):
    _add_application(job["id"])
    assert screen().buttons[-1] == [{"text": HOME, "callback_data": "home:hr"}]


def test_empty_hr_sections_are_not_dead_ends(hr):
    for reply in (actions.hr_jobs(_profile()), actions.hr_new_page(_profile()), actions.hr_interviews(_profile())):
        assert _last_row(reply) == ["home:hr"]


def test_candidate_screens_lead_back_to_the_candidate_menu(client, telegram_on, job):
    candidate_id = _register_candidate(client, "cand@example.com")
    _link(candidate_id, telegram_user_id=HR_TG)
    assert _last_row(actions.applications_page(_profile())) == ["home:candidate"]  # none yet

    application_id = _apply(job["id"], candidate_id)
    assert actions.applications_page(_profile()).buttons[-1] == [{"text": HOME, "callback_data": "home:candidate"}]
    assert _last_row(actions.application_detail(_profile(), application_id, 0)) == ["apps:0", "home:candidate"]


def test_hr_buttons_without_an_hr_link_offer_the_menu(telegram_on):
    for reply in (
        actions.hr_jobs(_profile()),
        actions.hr_stats(_profile()),
        actions.hr_application_detail(_profile(), 1),
        actions.applications_page(_profile()),
    ):
        assert reply.buttons == [[{"text": HOME, "callback_data": "home:"}]]


# --- deeper screens: back and the menu ---------------------------------------------


def test_deeper_hr_screens_offer_back_and_the_menu(hr, job):
    application_id = _add_application(job["id"], name="Jane Doe")

    assert _last_row(actions.hr_application_detail(_profile(), application_id, 1)) == ["hr:back:1", "home:hr"]
    assert _last_row(actions.hr_job_detail(_profile(), job["id"], 0)) == ["hr:jl:0", "home:hr"]
    # A list narrowed to one job leads back to that job's card.
    assert _last_row(actions.hr_list(_profile(), "all", job["id"])) == [f"hr:job:{job['id']}:0", "home:hr"]
    # The job picker goes back to the list as it was.
    assert _last_row(actions.hr_jobs_picker(_profile(), "new")) == ["hr:back:0", "home:hr"]
    assert _last_row(actions.hr_search(_profile(), "Jane")) == ["hr:ls:all:0:0", "home:hr"]
    assert _last_row(actions.hr_form_answers(_profile(), application_id, 1)) == [
        f"hr:app:{application_id}:1",
        "home:hr",
    ]

    interview_id = _interview(application_id, hr["id"])
    card = actions.hr_interview_card(_profile(), interview_id, "week", 0)
    assert _last_row(card) == ["hr:ivl:week:0", "home:hr"]
    assert "👤 Arizani ochish" in str(card.buttons)


# --- settings ----------------------------------------------------------------------


def test_settings_from_a_menu_return_to_it(hr):
    reply = actions.settings_page(_profile(), "hr")
    assert _callbacks(reply) == [
        "cfg:hr:new_applications:hr",
        "cfg:hr:reminders:hr",
        "cfg:hr:analysis:hr",
        "lang:open:hr",
        "home:hr",
    ]
    assert reply.buttons[-1][0]["text"] == HOME

    toggled = actions.toggle_setting(_profile(), "hr", "reminders", "hr")
    assert "🔕 Suhbat eslatmalari" in toggled.text
    assert toggled.buttons[-1] == [{"text": HOME, "callback_data": "home:hr"}]


def test_settings_ignore_an_unknown_origin(hr):
    callbacks = _callbacks(actions.settings_page(_profile(), "admin"))
    assert "cfg:hr:reminders" in callbacks and callbacks[-1] == "home:"


@pytest.mark.parametrize("data, home", [("cfg:open", "home:"), ("cfg:open:hr", "home:hr")])
def test_settings_button_through_the_handler(hr, data, home):
    query = _query(data)
    asyncio.run(handlers.on_settings_callback(query))
    assert "Xabarnoma sozlamalari" in query.message.edit_text.await_args.args[0]
    assert _markup_callbacks(query.message.edit_text.await_args)[-1] == home


def test_switches_through_the_handler_keep_the_origin(hr):
    query = _query("cfg:hr:reminders:hr")
    asyncio.run(handlers.on_settings_callback(query))
    call = query.message.edit_text.await_args
    assert "🔕 Suhbat eslatmalari" in call.args[0]
    assert "cfg:hr:reminders:hr" in _markup_callbacks(call) and _markup_callbacks(call)[-1] == "home:hr"

    # A switch on a message from before this change still works.
    query = _query("cfg:hr:reminders")
    asyncio.run(handlers.on_settings_callback(query))
    assert "✅ Suhbat eslatmalari" in query.message.edit_text.await_args.args[0]


def test_main_menu_button_opens_the_only_menu(hr):
    query = _query("home:")
    asyncio.run(handlers.on_home_callback(query, _state()))
    assert "HR menyusi" in query.message.edit_text.await_args.args[0]


# --- questions waiting for a typed answer ------------------------------------------


def test_questions_carry_a_cancel_button(hr, job):
    interview_id = _interview(_add_application(job["id"]), hr["id"])
    for reply in (
        actions.hr_search_prompt(_profile()),
        actions.hr_search(_profile(), "x"),
        actions.hr_meeting_link_prompt(_profile(), interview_id),
        actions.hr_set_meeting_link(_profile(), interview_id, "not a link"),
        actions.hr_note_prompt(_profile(), interview_id),
        actions.hr_add_note(_profile(), interview_id, "   "),
    ):
        assert reply.awaiting_input and reply.buttons == CANCEL_ROW


def test_question_is_asked_below_the_card_with_its_cancel_button(hr):
    query, state = _query("hr:find"), _state()
    asyncio.run(handlers.on_hr_callback(query, state))
    query.message.edit_text.assert_not_awaited()
    assert "Bekor qilish: /cancel" in query.message.answer.await_args.args[0]
    assert _markup_callbacks(query.message.answer.await_args) == ["nav:cancel"]
    state.set_state.assert_awaited_with(handlers.Search.waiting)
    query.answer.assert_awaited_once()


def test_answered_question_loses_its_cancel_button(hr):
    query, state = _query("hr:find"), _state()
    query.message.answer.return_value = MagicMock(message_id=42)
    asyncio.run(handlers.on_hr_callback(query, state))
    state.update_data.assert_any_await(question_id=42)

    # Too short: the question stays open, with its button.
    message, state = _message("J"), _state("Search:waiting", {"question_id": 42})
    message.bot.edit_message_reply_markup = AsyncMock()
    asyncio.run(handlers.on_search_text(message, state))
    message.bot.edit_message_reply_markup.assert_not_awaited()

    message, state = _message("Jane"), _state("Search:waiting", {"question_id": 42})
    message.bot.edit_message_reply_markup = AsyncMock()
    asyncio.run(handlers.on_search_text(message, state))
    message.bot.edit_message_reply_markup.assert_awaited_once_with(chat_id=HR_TG, message_id=42, reply_markup=None)
    state.update_data.assert_any_await(question_id=None)
    assert "Qidiruv" in message.answer.await_args.args[0]


def test_closing_an_uneditable_question_is_not_an_error():
    message, state = _message("/cancel"), _state("Search:waiting", {"question_id": 42})
    message.bot.edit_message_reply_markup = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message to edit not found")
    )
    asyncio.run(handlers.on_cancel(message, state))
    message.bot.edit_message_reply_markup.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Bekor qilindi."


@pytest.mark.parametrize("waiting, text", [("Search:waiting", "Bekor qilindi."), (None, "Bekor qiladigan narsa yo'q.")])
def test_cancel_button(waiting, text):
    query, state = _query("nav:cancel"), _state(waiting)
    asyncio.run(handlers.on_cancel_callback(query, state))
    state.set_state.assert_awaited_once_with(None)
    assert query.message.edit_text.await_args.args[0] == text
    query.answer.assert_awaited_once()


# --- plain text answers ------------------------------------------------------------


@pytest.mark.parametrize("handler", [handlers.on_status, handlers.on_help, handlers.on_unknown])
def test_text_answers_offer_the_menu(telegram_on, handler):
    message = _message()
    asyncio.run(handler(message))
    assert _markup_callbacks(message.answer.await_args) == ["home:"]


def test_cancel_command_offers_the_menu():
    message, state = _message("/cancel"), _state("MeetingLink:waiting")
    asyncio.run(handlers.on_cancel(message, state))
    assert message.answer.await_args.args[0] == "Bekor qilindi."
    assert _markup_callbacks(message.answer.await_args) == ["home:"]


def test_unlink_cancel_offers_the_menu(telegram_on):
    assert actions.unlink_choice(_profile(), "keep").buttons == [[{"text": HOME, "callback_data": "home:"}]]


def test_a_failing_action_still_offers_the_menu():
    def boom(*_):
        raise RuntimeError("database down")

    reply = asyncio.run(handlers._run(_profile(), boom))
    assert "Xatolik" in reply.text
    assert reply.buttons == [[{"text": HOME, "callback_data": "home:"}]]

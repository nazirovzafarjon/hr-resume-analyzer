"""aiogram handlers: private-chat commands mapped onto ``app.bot.actions``."""

from __future__ import annotations

import asyncio
import logging
from contextvars import ContextVar
from functools import partial
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    BufferedInputFile,
    InaccessibleMessage,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
    User,
)

from app.bot import actions
from app.bot.profile import set_chat_commands
from app.bot.texts import t
from app.core.database import SessionLocal
from app.services.telegram import linking
from app.services.telegram.linking import TelegramProfile

logger = logging.getLogger(__name__)

router = Router(name="linking")
# Account data is personal: the bot only answers in one-to-one chats.
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

#: The language the sender of the update being handled picked with /language
#: (``None``: none picked, follow the Telegram app). Set per update by
#: ``ChosenLanguage``; ``asyncio.to_thread`` carries it into the actions.
_chosen_language: ContextVar[str | None] = ContextVar("bot_chosen_language", default=None)


def _load_chosen_language(telegram_user_id: int) -> str | None:
    with SessionLocal() as db:
        return linking.chosen_language(db, telegram_user_id)


class ChosenLanguage(BaseMiddleware):
    """Look up the sender's /language choice once per update.

    A failed lookup is logged and the update is handled in the Telegram app
    language, as before /language existed: the bot never goes silent over it.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        chat = data.get("event_chat")
        chosen = None
        # The router answers private chats only; skip the lookup for the rest.
        if user is not None and chat is not None and chat.type == "private":
            try:
                chosen = await asyncio.to_thread(_load_chosen_language, user.id)
            except Exception:  # noqa: BLE001 -- fall back to the app language
                logger.exception("Loading the bot language failed")
        token = _chosen_language.set(chosen)
        try:
            return await handler(event, data)
        finally:
            _chosen_language.reset(token)


router.message.outer_middleware(ChosenLanguage())
router.callback_query.outer_middleware(ChosenLanguage())


def _language(user: User | None) -> str | None:
    """The language to answer ``user`` in: the one picked with /language, else the app's."""
    return _chosen_language.get() or (user.language_code if user else None)


def _profile(message: Message | InaccessibleMessage, user: User | None = None) -> TelegramProfile:
    """Who is talking: ``user`` (a button press) or the message's sender."""
    if user is None:
        user = getattr(message, "from_user", None)  # an InaccessibleMessage has no sender
        if user is None:
            raise ValueError("a message without a sender has no profile")
    return TelegramProfile(
        telegram_user_id=user.id,
        chat_id=message.chat.id,
        username=user.username,
        first_name=user.first_name,
        language_code=_language(user),
    )


async def _reply(message: Message, action: Callable[..., str], *args) -> None:
    """Send a text-only answer, with the "Main menu" button under it."""
    if message.from_user is None:
        return
    profile = _profile(message)
    try:
        text = await asyncio.to_thread(action, profile, *args)
    except Exception:  # noqa: BLE001 -- never leave the user without an answer
        logger.exception("Bot command failed")
        text = t(profile.language_code, "error")
    await message.answer(text, reply_markup=_home_markup(profile.language_code), disable_web_page_preview=True)


def _home_markup(language_code: str | None) -> InlineKeyboardMarkup | None:
    return _keyboard([actions.home_row(language_code)])


@router.message(CommandStart())
async def on_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    """Link with a token, or show the home screen with quick-action buttons."""
    if message.from_user is None:
        return
    await state.set_state(None)
    profile = _profile(message)
    try:
        text = await asyncio.to_thread(actions.start, profile, command.args)
        buttons = await asyncio.to_thread(actions.home_buttons, profile)
    except Exception:  # noqa: BLE001 -- never leave the user without an answer
        logger.exception("Bot /start failed")
        text, buttons = t(profile.language_code, "error"), []
    await message.answer(text, reply_markup=_keyboard(buttons), disable_web_page_preview=True)
    chosen = _chosen_language.get()
    if chosen and message.bot is not None:
        await set_chat_commands(message.bot, message.chat.id, chosen)


@router.callback_query(F.data.startswith("home:"))
async def on_home_callback(query: CallbackQuery, state: FSMContext) -> None:
    """``home:<hr|candidate>``: the role picker and the "switch menu" buttons."""
    if query.message is None:
        await _answer(query)
        return
    await state.set_state(None)
    profile = _profile(query.message, query.from_user)
    reply = await _run(profile, actions.home, profile, _data(query).split(":", 1)[1])
    await _show(query, reply)


@router.message(Command("status"))
async def on_status(message: Message) -> None:
    await _reply(message, actions.status)


@router.message(Command("unlink"))
async def on_unlink(message: Message) -> None:
    await _command(message, actions.unlink)


@router.callback_query(F.data.startswith("unl:"))
async def on_unlink_callback(query: CallbackQuery) -> None:
    """``unl:<hr|candidate|all|keep>``: the answer to ``/unlink`` with two accounts."""
    if query.message is None:
        await _answer(query)
        return
    profile = _profile(query.message, query.from_user)
    reply = await _run(profile, actions.unlink_choice, profile, _data(query).split(":", 1)[1])
    await _show(query, reply)


@router.message(Command("help"))
async def on_help(message: Message) -> None:
    await _reply(message, actions.help_text)


@router.message(Command("applications"))
async def on_applications(message: Message, state: FSMContext) -> None:
    """HR users get the filtered HR list (phase 8), candidates their own list."""
    if message.from_user is None:
        return
    profile = _profile(message)
    await _remember_list(state, ["ls", "all", 0])
    reply = await _run(profile, actions.applications_entry, profile)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.callback_query(F.data.startswith("apps:") | F.data.startswith("app:"))
async def on_application_callback(query: CallbackQuery) -> None:
    """List pages (``apps:<page>``) and cards (``app:<id>:<page>``) edit the message in place."""
    if query.message is None:
        await _answer(query)
        return
    profile = _profile(query.message, query.from_user)
    try:
        parts = _data(query).split(":")
        if parts[0] == "apps":
            reply = await _run(profile, actions.applications_page, profile, int(parts[1]))
        else:
            reply = await _run(profile, actions.application_detail, profile, int(parts[1]), int(parts[2]))
    except (IndexError, ValueError):
        await _answer(query)
        return
    await _show(query, reply)


@router.message(Command("new"))
async def on_new(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    await _remember_list(state, ["ls", "new", 0])
    reply = await _run(profile, actions.hr_new_page, profile, 0)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


async def _command(message: Message, action, *args) -> None:
    """Run a Reply-returning action for a command and send its answer."""
    if message.from_user is None:
        return
    profile = _profile(message)
    reply = await _run(profile, action, profile, *args)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.message(Command("jobs"))
async def on_jobs(message: Message) -> None:
    await _command(message, actions.hr_jobs, 0)


@router.message(Command("interviews"))
async def on_interviews(message: Message) -> None:
    await _command(message, actions.hr_interviews, "today", 0)


@router.message(Command("stats"))
async def on_stats(message: Message) -> None:
    await _command(message, actions.hr_stats, "7d")


@router.message(Command("settings"))
async def on_settings(message: Message) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    reply = await _run(profile, actions.settings_page, profile)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.message(Command("language"))
async def on_language(message: Message) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    reply = await _run(profile, actions.language_page, profile)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.callback_query(F.data.startswith("lang:"))
async def on_language_callback(query: CallbackQuery) -> None:
    """Language buttons.

    * ``lang:open[:<role>]`` -- show the choices (the button in /settings)
    * ``lang:<code>[:<role>]`` -- pick a language; the reply, the menus and
      the "/" command list switch to it at once
    """
    if query.message is None:
        await _answer(query)
        return
    profile = _profile(query.message, query.from_user)
    parts = _data(query).split(":")
    if len(parts) not in (2, 3):
        await _answer(query)
        return
    if parts[1] == actions.LANGUAGE_OPEN:
        reply = await _run(profile, actions.language_page, profile, *parts[2:])
        await _show(query, reply)
        return
    try:
        reply, chosen = await asyncio.to_thread(actions.choose_language, profile, *parts[1:])
    except Exception:  # noqa: BLE001 -- never leave the user without an answer
        logger.exception("Saving the bot language failed")
        reply, chosen = actions.Reply(t(profile.language_code, "error"), [actions.home_row(profile.language_code)]), None
    await _show(query, reply)
    if chosen and query.bot is not None and query.message is not None:
        await set_chat_commands(query.bot, query.message.chat.id, chosen)


@router.callback_query(F.data.startswith("cfg:"))
async def on_settings_callback(query: CallbackQuery) -> None:
    """Settings buttons.

    * ``cfg:open[:<role>]`` -- the "Settings" button of a home menu (the role
      is the menu to return to)
    * ``cfg:<kind>:<key>[:<role>]`` -- flip one notification switch of this
      user's own link
    """
    if query.message is None:
        await _answer(query)
        return
    profile = _profile(query.message, query.from_user)
    parts = _data(query).split(":")
    if parts[1:2] == ["open"] and len(parts) <= 3:
        reply = await _run(profile, actions.settings_page, profile, *parts[2:])
    elif len(parts) in (3, 4):
        reply = await _run(profile, actions.toggle_setting, profile, *parts[1:])
    else:
        await _answer(query)
        return
    await _show(query, reply)


class MeetingLink(StatesGroup):
    """Waiting for the meeting link of ``interview_id`` (kept in the FSM data).

    The default in-memory FSM storage is enough: the bot runs as one process,
    and a restart only means the HR user taps "add link" again.
    """

    waiting = State()


class Search(StatesGroup):
    """Waiting for the text to search applications by (phase 8)."""

    waiting = State()


class InterviewNote(StatesGroup):
    """Waiting for a note to append to an interview (phase 9; ids in the FSM data)."""

    waiting = State()


async def _remember_list(state: FSMContext, context: list) -> None:
    """Remember the list a card is opened from, for its "back" button.

    Kept in the FSM data (in memory): after a bot restart "back" falls back
    to the unreviewed applications.
    """
    await state.update_data(hr_list=context)


@router.message(Command("cancel"))
async def on_cancel(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    waiting = await state.get_state()
    await state.set_state(None)
    await _close_question(message, state)
    key = "cancelled" if waiting else "nothing_to_cancel"
    lang = _language(message.from_user)
    await message.answer(t(lang, key), reply_markup=_home_markup(lang))


@router.callback_query(F.data == actions.CANCEL_INPUT)
async def on_cancel_callback(query: CallbackQuery, state: FSMContext) -> None:
    """The cancel button under a question: same as /cancel, the card above stays."""
    if query.message is None:
        await _answer(query)
        return
    waiting = await state.get_state()
    await state.set_state(None)
    key = "cancelled" if waiting else "nothing_to_cancel"
    await _show(query, actions.Reply(t(_language(query.from_user), key)))


@router.message(MeetingLink.waiting, F.text, ~F.text.startswith("/"))
async def on_meeting_link(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    data = await state.get_data()
    reply = await _run(
        profile, actions.hr_set_meeting_link, profile, int(data["interview_id"]), message.text, int(data["page"])
    )
    if not reply.awaiting_input:
        await state.set_state(None)
        await _close_question(message, state)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.message(InterviewNote.waiting, F.text, ~F.text.startswith("/"))
async def on_interview_note(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    data = await state.get_data()
    reply = await _run(
        profile,
        actions.hr_add_note,
        profile,
        int(data["note_interview_id"]),
        message.text,
        data.get("note_tab", "today"),
        int(data.get("note_page", 0)),
    )
    if not reply.awaiting_input:
        await state.set_state(None)
        await _close_question(message, state)
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


@router.message(Search.waiting, F.text, ~F.text.startswith("/"))
async def on_search_text(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    profile = _profile(message)
    reply = await _run(profile, actions.hr_search, profile, message.text, 0)
    if not reply.awaiting_input:
        await state.set_state(None)
        await _close_question(message, state)
        await _remember_list(state, ["sr", message.text])
    await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)


async def _list_reply(profile: TelegramProfile, context, page: int) -> "actions.Reply":
    """Re-open a remembered list (``["ls", filter, job]`` or ``["sr", text]``)."""
    if context and context[0] == "sr":
        return await _run(profile, actions.hr_search, profile, context[1], page)
    if context and context[0] == "ls":
        return await _run(profile, actions.hr_list, profile, context[1], int(context[2]), page)
    return await _run(profile, actions.hr_new_page, profile, page)


@router.callback_query(F.data.startswith("hr:"))
async def on_hr_callback(query: CallbackQuery, state: FSMContext) -> None:
    """HR callbacks.

    * ``hr:new:<page>`` -- page of unreviewed applications
    * ``hr:app:<id>:<page>`` -- one application's card
    * ``hr:set:<id>:<status>:<page>`` -- change the status (final decisions ask first)
    * ``hr:ok:<id>:<status>:<page>`` -- confirmed final decision
    * ``hr:iv:<id>:<page>`` -- schedule an interview: pick a day
    * ``hr:ivd:<id>:<YYYYMMDD>:<page>`` -- pick a time on that day
    * ``hr:ivt:<id>:<YYYYMMDDHHMM>:<minutes>:<page>`` -- review, choose the duration
    * ``hr:ivok:<id>:<YYYYMMDDHHMM>:<minutes>:<page>`` -- create the interview
    * ``hr:ivlink:<interview id>:<page>`` -- ask for the meeting link
    * ``hr:rs`` / ``hr:rsd`` / ``hr:rst`` / ``hr:rsok`` -- the same steps to
      reschedule, keyed by the interview id
    * ``hr:ivx:<interview id>:<page>`` -- ask before cancelling an interview
    * ``hr:ivxok:<interview id>:<page>`` -- cancel it
    * ``hr:ls:<filter>:<job id or 0>:<page>`` -- filtered list (phase 8)
    * ``hr:sr:<page>`` -- page of the last search; ``hr:find`` -- ask for one
    * ``hr:back:<page>`` -- back to the list the card was opened from
    * ``hr:jobs:<filter>`` -- pick a job to narrow the list to
    * ``hr:cv`` / ``hr:fa`` / ``hr:aix:<id>:<page>`` -- resume file, form answers, AI summary
    * ``hr:ai`` / ``hr:air:<id>:<page>`` -- start (or re-run) the AI analysis
    * ``hr:aiall`` / ``hr:aiallok:<job id or 0>`` -- analyse the new ones (asks first)
    * ``hr:jl:<page>`` / ``hr:job:<id>:<page>`` -- jobs and one job (phase 9)
    * ``hr:ivl:<tab>:<page>`` / ``hr:ivc:<interview id>:<tab>:<page>`` -- interviews, one interview
    * ``hr:ivdone`` / ``hr:ivnote:<interview id>:<tab>:<page>`` -- mark completed, add a note
    * ``hr:st:<7d|30d|90d>`` -- stats
    """
    if query.message is None:
        await _answer(query)
        return
    profile = _profile(query.message, query.from_user)
    # Any other button abandons a pending meeting-link or search question
    # (the remembered list stays).
    await state.set_state(None)
    try:
        parts = _data(query).split(":")
        if parts[1] == "iv":
            reply = await _run(profile, actions.hr_schedule_days, profile, int(parts[2]), int(parts[3]))
        elif parts[1] == "ivd":
            reply = await _run(profile, actions.hr_schedule_times, profile, int(parts[2]), parts[3], int(parts[4]))
        elif parts[1] in ("ivt", "ivok"):
            step: Callable[..., actions.Reply] = (
                actions.hr_schedule_review if parts[1] == "ivt" else actions.hr_schedule_confirm
            )
            reply = await _run(profile, step, profile, int(parts[2]), parts[3], int(parts[4]), int(parts[5]))
        elif parts[1] == "rs":
            reply = await _run(profile, actions.hr_reschedule_days, profile, int(parts[2]), int(parts[3]))
        elif parts[1] == "rsd":
            reply = await _run(profile, actions.hr_reschedule_times, profile, int(parts[2]), parts[3], int(parts[4]))
        elif parts[1] in ("rst", "rsok"):
            step = actions.hr_reschedule_review if parts[1] == "rst" else actions.hr_reschedule_confirm
            reply = await _run(profile, step, profile, int(parts[2]), parts[3], int(parts[4]), int(parts[5]))
        elif parts[1] in ("ivx", "ivxok"):
            reply = await _run(
                profile,
                partial(actions.hr_cancel_interview, confirmed=parts[1] == "ivxok"),
                profile,
                int(parts[2]),
                int(parts[3]),
            )
        elif parts[1] == "ivlink":
            interview_id, page = int(parts[2]), int(parts[3])
            reply = await _run(profile, actions.hr_meeting_link_prompt, profile, interview_id, page)
            if reply.awaiting_input:
                await state.set_state(MeetingLink.waiting)
                await state.update_data(interview_id=interview_id, page=page)
                await _ask(query, reply, state)
                return
        elif parts[1] == "new":
            await _remember_list(state, ["ls", "new", 0])
            reply = await _run(profile, actions.hr_new_page, profile, int(parts[2]))
        elif parts[1] == "ls":
            context = ["ls", parts[2], int(parts[3])]
            await _remember_list(state, context)
            reply = await _list_reply(profile, context, int(parts[4]))
        elif parts[1] in ("sr", "back"):
            reply = await _list_reply(profile, (await state.get_data()).get("hr_list"), int(parts[2]))
        elif parts[1] == "jobs":
            reply = await _run(profile, actions.hr_jobs_picker, profile, parts[2])
        elif parts[1] == "find":
            reply = await _run(profile, actions.hr_search_prompt, profile)
            if reply.awaiting_input:
                await state.set_state(Search.waiting)
                await _ask(query, reply, state)
                return
        elif parts[1] == "cv":
            reply = await _run(profile, actions.hr_resume, profile, int(parts[2]), int(parts[3]))
            # Keep the card; the file (or why there is none) comes below it.
            await _send(query, reply)
            return
        elif parts[1] == "fa":
            reply = await _run(profile, actions.hr_form_answers, profile, int(parts[2]), int(parts[3]))
        elif parts[1] == "aix":
            reply = await _run(profile, actions.hr_analysis_summary, profile, int(parts[2]), int(parts[3]))
        elif parts[1] in ("ai", "air"):
            reply = await _run(
                profile,
                partial(actions.hr_start_analysis, force=parts[1] == "air"),
                profile,
                int(parts[2]),
                int(parts[3]),
            )
        elif parts[1] in ("aiall", "aiallok"):
            reply = await _run(
                profile, partial(actions.hr_analyze_all, confirmed=parts[1] == "aiallok"), profile, int(parts[2])
            )
        elif parts[1] == "jl":
            reply = await _run(profile, actions.hr_jobs, profile, int(parts[2]))
        elif parts[1] == "job":
            reply = await _run(profile, actions.hr_job_detail, profile, int(parts[2]), int(parts[3]))
        elif parts[1] == "ivl":
            reply = await _run(profile, actions.hr_interviews, profile, parts[2], int(parts[3]))
        elif parts[1] == "ivc":
            reply = await _run(profile, actions.hr_interview_card, profile, int(parts[2]), parts[3], int(parts[4]))
        elif parts[1] == "ivdone":
            reply = await _run(profile, actions.hr_interview_done, profile, int(parts[2]), parts[3], int(parts[4]))
        elif parts[1] == "ivnote":
            interview_id, tab, page = int(parts[2]), parts[3], int(parts[4])
            reply = await _run(profile, actions.hr_note_prompt, profile, interview_id, tab, page)
            if reply.awaiting_input:
                await state.set_state(InterviewNote.waiting)
                await state.update_data(note_interview_id=interview_id, note_tab=tab, note_page=page)
                await _ask(query, reply, state)
                return
        elif parts[1] == "st":
            reply = await _run(profile, actions.hr_stats, profile, parts[2])
        elif parts[1] == "app":
            reply = await _run(profile, actions.hr_application_detail, profile, int(parts[2]), int(parts[3]))
        elif parts[1] in ("set", "ok"):
            reply = await _run(
                profile,
                partial(actions.hr_set_status, confirmed=parts[1] == "ok"),
                profile,
                int(parts[2]),
                parts[3],
                int(parts[4]),
            )
        else:
            raise ValueError(parts[1])
    except (IndexError, ValueError):
        await _answer(query)
        return
    await _show(query, reply)


def _data(query: CallbackQuery) -> str:
    """The button's callback data (the router's ``F.data`` filters ensure it is set)."""
    return query.data or ""


async def _answer(query: CallbackQuery) -> None:
    """Stop the button's spinner; a query Telegram already expired is not an error."""
    try:
        await query.answer()
    except TelegramBadRequest:
        pass


async def _show(query: CallbackQuery, reply: "actions.Reply") -> None:
    message = query.message
    if message is None:
        await _answer(query)
        return
    if not isinstance(message, InaccessibleMessage):
        try:
            await message.edit_text(
                reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True
            )
        except TelegramBadRequest as exc:
            # The same button pressed twice: the message already shows this.
            if "message is not modified" not in str(exc):
                # A message too old (or not editable): send the content anew.
                await message.answer(
                    reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True
                )
    else:
        # Older than Telegram lets bots read (InaccessibleMessage): it cannot be
        # edited, so the content comes as a new message.
        await message.answer(reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True)
    await _answer(query)


async def _ask(query: CallbackQuery, reply: "actions.Reply", state: FSMContext) -> None:
    """Ask for a typed answer in a new message (with its cancel button); the card stays."""
    if query.message is None:
        await _answer(query)
        return
    sent = await query.message.answer(
        reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True
    )
    # Remembered so the cancel button can be taken off once the question is answered.
    await state.update_data(question_id=getattr(sent, "message_id", None))
    await _answer(query)


async def _close_question(message: Message, state: FSMContext) -> None:
    """Take the cancel button off the question that was just answered or cancelled."""
    question_id = (await state.get_data()).get("question_id")
    if not isinstance(question_id, int):
        return
    await state.update_data(question_id=None)
    if message.bot is None:
        return
    try:
        await message.bot.edit_message_reply_markup(
            chat_id=message.chat.id, message_id=question_id, reply_markup=None
        )
    except TelegramBadRequest:
        pass  # already edited, or too old to edit: the button just stays


async def _send(query: CallbackQuery, reply: "actions.Reply") -> None:
    """Send a reply as a new message (a document when it carries one)."""
    if query.message is None:
        await _answer(query)
        return
    if reply.document is not None:
        content, filename = reply.document
        try:
            await query.message.answer_document(BufferedInputFile(content, filename=filename), caption=reply.text)
        except Exception:  # noqa: BLE001 -- e.g. over Telegram's 50 MB limit, file gone
            logger.exception("Sending a resume file to Telegram failed")
            await query.message.answer(t(_language(query.from_user), "resume_send_failed"))
    else:
        await query.message.answer(
            reply.text, reply_markup=_keyboard(reply.buttons), disable_web_page_preview=True
        )
    await _answer(query)


async def _run(profile: TelegramProfile, action, *args) -> "actions.Reply":
    try:
        return await asyncio.to_thread(action, *args)
    except Exception:  # noqa: BLE001 -- never leave the user without an answer
        logger.exception("Bot action failed")
        return actions.Reply(t(profile.language_code, "error"), [actions.home_row(profile.language_code)])


def _keyboard(rows: actions.Buttons) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(**button) for button in row] for row in rows]
    )


# Registered last: only what no handler above took reaches these.


@router.message()
async def on_unknown(message: Message) -> None:
    """An unknown command or a stray message gets a pointer to /help and the menu."""
    if message.from_user is None:
        return
    lang = _language(message.from_user)
    await message.answer(t(lang, "unknown"), reply_markup=_home_markup(lang))


@router.callback_query()
async def on_unknown_callback(query: CallbackQuery) -> None:
    """A button from an older bot version: just stop its spinner."""
    await _answer(query)

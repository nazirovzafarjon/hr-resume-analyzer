"""HR interview scheduling, rescheduling and cancelling from the bot."""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.bot.actions import clock
from app.bot.actions.common import (
    Buttons,
    Reply,
    _cancel_input,
    _not_hr,
)
from app.bot.actions.hr_applications import (
    _CLOSED_STATUSES,
    _back_to_card,
    _back_to_list,
    _card_after_change,
    _current_status,
    _hr_card,
    _hr_for,
    _owned_application,
)
from app.bot.texts import (
    t,
    weekday_label,
)
from app.core.config import settings
from app.core.database import SessionLocal
from app.crud import interview as interview_crud
from app.models.application import Application
from app.models.interview import Interview, InterviewStatus
from app.schemas.interview import InterviewCreate, InterviewUpdate, clean_meeting_link
from app.services import audit
from app.services.telegram import notifier
from app.services.telegram.linking import TelegramProfile

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HR: schedule an interview from the bot (phase 6)
# ---------------------------------------------------------------------------
#
# Card -> day (hr:iv) -> time (hr:ivd) -> review with duration (hr:ivt)
# -> create (hr:ivok). Every step carries its choices in the callback data,
# so nothing is kept between taps; only the optional meeting link afterwards
# waits for a text message (hr:ivlink, see ``Reply.awaiting_input``).
# Times are picked in ``TELEGRAM_TIMEZONE`` and stored in UTC.

#: Days offered in the day picker.
SCHEDULE_DAYS = 7
#: Start times offered (local time): every 30 minutes, 09:00-18:30.
SLOT_TIMES = tuple(time(hour, minute) for hour in range(9, 19) for minute in (0, 30))
#: Durations offered on the review card, in minutes.
DURATIONS = (30, 45, 60, 90)
DEFAULT_DURATION = 60
#: A slot must start at least this far ahead to be offered or booked.
MIN_LEAD = timedelta(minutes=15)
_DAY_FORMAT = "%Y%m%d"
_SLOT_FORMAT = "%Y%m%d%H%M"


def _free_slots(day: date) -> list[datetime]:
    """The day's start times (local, aware) that are still far enough ahead."""
    tz = notifier.local_timezone()
    earliest = clock.local_now() + MIN_LEAD
    slots = [datetime.combine(day, slot, tzinfo=tz) for slot in SLOT_TIMES]
    return [slot for slot in slots if slot >= earliest]


def _bookable_days() -> list[date]:
    """The next ``SCHEDULE_DAYS`` days that still have a free slot."""
    today = clock.local_now().date()
    days = [today + timedelta(days=offset) for offset in range(SCHEDULE_DAYS + 1)]
    return [day for day in days if _free_slots(day)][:SCHEDULE_DAYS]


def _parse_day(value: str) -> date | None:
    try:
        day = datetime.strptime(value, _DAY_FORMAT).date()
    except ValueError:
        return None
    return day if day in _bookable_days() else None


def _parse_slot(value: str) -> datetime | None:
    """A ``YYYYMMDDHHMM`` slot as a local aware datetime, if it is still bookable."""
    try:
        naive = datetime.strptime(value, _SLOT_FORMAT)
    except ValueError:
        return None
    if naive.time() not in SLOT_TIMES:
        return None
    slot = naive.replace(tzinfo=notifier.local_timezone())
    return slot if slot >= clock.local_now() + MIN_LEAD else None


def _load_schedulable(db, profile: TelegramProfile, application_id: int, page: int):
    """``(user, application, None)`` or ``(None, None, error reply)``."""
    lang = profile.language_code
    user = _hr_for(db, profile)
    if user is None:
        return None, None, _not_hr(lang)
    application = _owned_application(db, user, application_id)
    if application is None:
        return None, None, Reply(t(lang, "app_not_found"), [_back_to_list(lang, page)])
    if _current_status(application) in _CLOSED_STATUSES:
        return None, None, _hr_card(lang, application, page, notice=t(lang, "iv_closed"))
    return user, application, None


def _schedule_heading(lang: str | None, application: Application) -> str:
    return t(
        lang,
        "iv_heading",
        name=html.escape(application.name or "—"),
        position=html.escape(application.job.position),
    )


def _day_label(lang: str | None, day: date) -> str:
    return f"{weekday_label(lang, day.weekday())}, {day.strftime('%d.%m')}"


@dataclass(frozen=True)
class _Target:
    """What a picker step is about, loaded fresh on every tap."""

    user: object
    application: Application
    interview: Interview | None
    heading: str


@dataclass(frozen=True)
class _Flow:
    """One day -> time -> review -> confirm flow and its callback prefixes.

    Scheduling (``hr:iv…``) is keyed by the application id, rescheduling
    (``hr:rs…``, phase 7) by the interview id.
    """

    days: str
    times: str
    review: str
    confirm: str
    confirm_label: str


_SCHEDULE = _Flow("iv", "ivd", "ivt", "ivok", "btn_iv_confirm")
_RESCHEDULE = _Flow("rs", "rsd", "rst", "rsok", "btn_iv_reschedule_confirm")


def _load_target(db, profile: TelegramProfile, flow: _Flow, target_id: int, page: int):
    """``(_Target, None)`` or ``(None, error reply)``."""
    lang = profile.language_code
    if flow is _SCHEDULE:
        user, application, error = _load_schedulable(db, profile, target_id, page)
        if error is not None:
            return None, error
        return _Target(user, application, None, _schedule_heading(lang, application)), None
    user, interview, error = _load_reschedulable(db, profile, target_id, page)
    if error is not None:
        return None, error
    application = interview.candidate
    heading = t(
        lang,
        "iv_reschedule_heading",
        name=html.escape(application.name or "—"),
        position=html.escape(application.job.position),
        date=notifier.format_date(interview.scheduled_at, with_time=True),
    )
    return _Target(user, application, interview, heading), None


def _initial_duration(interview: Interview | None) -> int:
    """Rescheduling keeps the interview's length when the picker offers it."""
    if interview is not None and interview.duration_minutes in DURATIONS:
        return interview.duration_minutes
    return DEFAULT_DURATION


def _pick_day(profile: TelegramProfile, flow: _Flow, target_id: int, page: int, notice: str | None = None) -> Reply:
    lang = profile.language_code
    with SessionLocal() as db:
        target, error = _load_target(db, profile, flow, target_id, page)
        if error is not None:
            return error
        heading, application_id = target.heading, target.application.id

    lines = [notice, ""] if notice else []
    lines += [heading, "", t(lang, "iv_pick_day", tz=html.escape(settings.TELEGRAM_TIMEZONE))]
    days = [
        {"text": _day_label(lang, day), "callback_data": f"hr:{flow.times}:{target_id}:{day.strftime(_DAY_FORMAT)}:{page}"}
        for day in _bookable_days()
    ]
    buttons: Buttons = [days[i : i + 3] for i in range(0, len(days), 3)]
    buttons.append([{"text": t(lang, "btn_cancel"), "callback_data": f"hr:app:{application_id}:{page}"}])
    return Reply("\n".join(lines), buttons)


def _pick_time(profile: TelegramProfile, flow: _Flow, target_id: int, day_value: str, page: int) -> Reply:
    lang = profile.language_code
    day = _parse_day(day_value)
    if day is None:
        return _pick_day(profile, flow, target_id, page, notice=t(lang, "iv_slot_gone"))
    with SessionLocal() as db:
        target, error = _load_target(db, profile, flow, target_id, page)
        if error is not None:
            return error
        heading = target.heading
        duration = _initial_duration(target.interview)

    lines = [heading, "", t(lang, "iv_pick_time", day=_day_label(lang, day))]
    slots = [
        {
            "text": slot.strftime("%H:%M"),
            "callback_data": f"hr:{flow.review}:{target_id}:{slot.strftime(_SLOT_FORMAT)}:{duration}:{page}",
        }
        for slot in _free_slots(day)
    ]
    buttons: Buttons = [slots[i : i + 4] for i in range(0, len(slots), 4)]
    buttons.append([{"text": t(lang, "btn_back_step"), "callback_data": f"hr:{flow.days}:{target_id}:{page}"}])
    return Reply("\n".join(lines), buttons)


def _review(profile: TelegramProfile, flow: _Flow, target_id: int, slot_value: str, duration: int, page: int) -> Reply:
    lang = profile.language_code
    slot = _parse_slot(slot_value)
    if slot is None or duration not in DURATIONS:
        return _pick_day(profile, flow, target_id, page, notice=t(lang, "iv_slot_gone"))
    with SessionLocal() as db:
        target, error = _load_target(db, profile, flow, target_id, page)
        if error is not None:
            return error
        heading = target.heading
        if target.interview is not None:
            interviewer = target.interview.interviewer
        else:
            interviewer = target.user.full_name or target.user.email

    text = "\n".join(
        [
            heading,
            "",
            f"🕒 <b>{notifier.format_date(slot, with_time=True)}</b>",
            t(lang, "iv_duration", minutes=str(duration)),
            t(lang, "iv_interviewer", name=html.escape(interviewer)),
            "",
            t(lang, "iv_review_hint"),
        ]
    )
    durations = [
        {
            "text": f"{'✓ ' if minutes == duration else ''}{t(lang, 'iv_minutes', minutes=str(minutes))}",
            "callback_data": f"hr:{flow.review}:{target_id}:{slot_value}:{minutes}:{page}",
        }
        for minutes in DURATIONS
    ]
    buttons: Buttons = [
        durations,
        [{"text": t(lang, flow.confirm_label), "callback_data": f"hr:{flow.confirm}:{target_id}:{slot_value}:{duration}:{page}"}],
        [{"text": t(lang, "btn_back_step"), "callback_data": f"hr:{flow.times}:{target_id}:{slot_value[:8]}:{page}"}],
    ]
    return Reply(text, buttons)


def hr_schedule_days(profile: TelegramProfile, application_id: int, page: int = 0, notice: str | None = None) -> Reply:
    """Step 1: pick a day."""
    return _pick_day(profile, _SCHEDULE, application_id, page, notice)


def hr_schedule_times(profile: TelegramProfile, application_id: int, day_value: str, page: int = 0) -> Reply:
    """Step 2: pick a start time on the chosen day."""
    return _pick_time(profile, _SCHEDULE, application_id, day_value, page)


def hr_schedule_review(
    profile: TelegramProfile, application_id: int, slot_value: str, duration: int, page: int = 0
) -> Reply:
    """Step 3: the summary, with the duration to choose and the confirm button."""
    return _review(profile, _SCHEDULE, application_id, slot_value, duration, page)


def hr_schedule_confirm(
    profile: TelegramProfile, application_id: int, slot_value: str, duration: int, page: int = 0
) -> Reply:
    """Step 4: create the interview, exactly like ``POST /api/interviews``.

    The HR user is the interviewer and the owner; the creation is audited as
    ``CREATE_INTERVIEW`` with ``via: telegram``. A second tap on the same
    button finds the interview it already created instead of booking twice.
    Reminders follow from the regular reminder scan.
    """
    lang = profile.language_code
    slot = _parse_slot(slot_value)
    if slot is None or duration not in DURATIONS:
        return hr_schedule_days(profile, application_id, page, notice=t(lang, "iv_slot_gone"))
    scheduled_at = slot.astimezone(timezone.utc)

    with SessionLocal() as db:
        user, application, error = _load_schedulable(db, profile, application_id, page)
        if error is not None:
            return error
        interview = (
            db.query(Interview)
            .filter(
                Interview.candidate_id == application.id,
                Interview.status == InterviewStatus.UPCOMING,
                Interview.scheduled_at == scheduled_at,
            )
            .first()
        )
        if interview is None:
            interview = interview_crud.create_interview(
                db,
                InterviewCreate(
                    candidate_id=application.id,
                    interviewer=user.full_name or user.email,
                    scheduled_at=scheduled_at,
                    duration_minutes=duration,
                ),
                application.job.owner_id,
            )
            audit.record(
                db,
                audit.AuditAction.CREATE_INTERVIEW,
                resource_type=audit.AuditResource.INTERVIEW,
                resource_id=interview.id,
                actor=user,
                details={"candidate_id": application.id, "via": "telegram"},
            )
            logger.info(
                "Interview scheduled from Telegram: interview_id=%s application_id=%s user_id=%s",
                interview.id,
                application.id,
                user.id,
            )
        return _scheduled_reply(lang, interview, application, page, t(lang, "iv_scheduled"))


def _scheduled_reply(
    lang: str | None,
    interview: Interview,
    application: Application,
    page: int,
    title: str,
    hint: str = "iv_reminders_hint",
) -> Reply:
    lines = [
        title,
        "",
        _schedule_heading(lang, application),
        f"🕒 <b>{notifier.format_date(interview.scheduled_at, with_time=True)}</b>",
        t(lang, "iv_duration", minutes=str(interview.duration_minutes)),
    ]
    if interview.meeting_link:
        lines.append(f"🔗 {html.escape(interview.meeting_link)}")
    lines += ["", t(lang, hint)]
    link_key = "btn_change_link" if interview.meeting_link else "btn_add_link"
    buttons: Buttons = [
        [{"text": t(lang, link_key), "callback_data": f"hr:ivlink:{interview.id}:{page}"}],
        _back_to_card(lang, application.id, page),
    ]
    return Reply("\n".join(lines), buttons)


def _owned_upcoming_interview(db, user, interview_id: int) -> Interview | None:
    interview = interview_crud.get_interview_by_id(db, interview_id, user.id)
    if interview is None or interview.status != InterviewStatus.UPCOMING:
        return None
    if clock.as_utc(interview.scheduled_at) <= clock.now():
        return None
    return interview


def hr_meeting_link_prompt(profile: TelegramProfile, interview_id: int, page: int = 0) -> Reply:
    """Ask for the meeting link; the next text message is the answer."""
    lang = profile.language_code
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        if _owned_upcoming_interview(db, user, interview_id) is None:
            return Reply(t(lang, "iv_not_found"), [_back_to_list(lang, page)])
    return Reply(t(lang, "iv_link_prompt"), _cancel_input(lang), awaiting_input=True)


def _clean_meeting_link(text: str) -> str | None:
    """The same rule as the API (``schemas.interview.clean_meeting_link``)."""
    value = (text or "").strip()
    if not value or len(value) > 1024:
        return None
    try:
        return clean_meeting_link(value)
    except ValueError:
        return None


def hr_set_meeting_link(profile: TelegramProfile, interview_id: int, text: str, page: int = 0) -> Reply:
    """Store the meeting link like ``PATCH /api/interviews/{id}`` (audited)."""
    lang = profile.language_code
    link = _clean_meeting_link(text)
    if link is None:
        return Reply(t(lang, "iv_link_invalid"), _cancel_input(lang), awaiting_input=True)
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        interview = _owned_upcoming_interview(db, user, interview_id)
        if interview is None:
            return Reply(t(lang, "iv_not_found"), [_back_to_list(lang, page)])
        interview = interview_crud.update_interview(db, interview, InterviewUpdate(meeting_link=link))
        audit.record(
            db,
            audit.AuditAction.UPDATE_INTERVIEW,
            resource_type=audit.AuditResource.INTERVIEW,
            resource_id=interview.id,
            actor=user,
            details={"fields": ["meeting_link"], "via": "telegram"},
        )
        return _scheduled_reply(lang, interview, interview.candidate, page, t(lang, "iv_link_saved"))


# ---------------------------------------------------------------------------
# HR: reschedule or cancel an interview from the bot (phase 7)
# ---------------------------------------------------------------------------
#
# Card -> day (hr:rs) -> time (hr:rsd) -> review (hr:rst) -> save (hr:rsok),
# the same pickers as scheduling, keyed by the interview id. Cancelling asks
# first (hr:ivx) and then sets the status (hr:ivxok). Both go through the
# same CRUD call as ``PATCH /api/interviews/{id}``, so the candidate's
# Telegram message and the reminders follow the new state.


def _load_reschedulable(db, profile: TelegramProfile, interview_id: int, page: int):
    """``(user, interview, None)`` or ``(None, None, error reply)``."""
    lang = profile.language_code
    user = _hr_for(db, profile)
    if user is None:
        return None, None, _not_hr(lang)
    interview = _owned_upcoming_interview(db, user, interview_id)
    if interview is None or interview.candidate is None or interview.candidate.job.owner_id != user.id:
        return None, None, Reply(t(lang, "iv_not_found"), [_back_to_list(lang, page)])
    return user, interview, None


def hr_reschedule_days(profile: TelegramProfile, interview_id: int, page: int = 0, notice: str | None = None) -> Reply:
    return _pick_day(profile, _RESCHEDULE, interview_id, page, notice)


def hr_reschedule_times(profile: TelegramProfile, interview_id: int, day_value: str, page: int = 0) -> Reply:
    return _pick_time(profile, _RESCHEDULE, interview_id, day_value, page)


def hr_reschedule_review(
    profile: TelegramProfile, interview_id: int, slot_value: str, duration: int, page: int = 0
) -> Reply:
    return _review(profile, _RESCHEDULE, interview_id, slot_value, duration, page)


def hr_reschedule_confirm(
    profile: TelegramProfile, interview_id: int, slot_value: str, duration: int, page: int = 0
) -> Reply:
    """Move the interview, like ``PATCH /api/interviews/{id}`` (audited).

    A second tap finds the interview already at that time and changes nothing.
    """
    lang = profile.language_code
    slot = _parse_slot(slot_value)
    if slot is None or duration not in DURATIONS:
        return hr_reschedule_days(profile, interview_id, page, notice=t(lang, "iv_slot_gone"))
    scheduled_at = slot.astimezone(timezone.utc)

    with SessionLocal() as db:
        user, interview, error = _load_reschedulable(db, profile, interview_id, page)
        if error is not None:
            return error
        fields: dict[str, Any] = {}
        if clock.as_utc(interview.scheduled_at) != scheduled_at:
            fields["scheduled_at"] = scheduled_at
        if interview.duration_minutes != duration:
            fields["duration_minutes"] = duration
        if fields:
            interview = interview_crud.update_interview(db, interview, InterviewUpdate(**fields))
            audit.record(
                db,
                audit.AuditAction.UPDATE_INTERVIEW,
                resource_type=audit.AuditResource.INTERVIEW,
                resource_id=interview.id,
                actor=user,
                details={"fields": sorted(fields), "via": "telegram"},
            )
            logger.info(
                "Interview rescheduled from Telegram: interview_id=%s user_id=%s", interview.id, user.id
            )
        return _scheduled_reply(
            lang, interview, interview.candidate, page, t(lang, "iv_rescheduled"), hint="iv_change_hint"
        )


def hr_cancel_interview(
    profile: TelegramProfile, interview_id: int, page: int = 0, *, confirmed: bool = False
) -> Reply:
    """Ask first, then cancel like ``PATCH /api/interviews/{id}`` with ``status=cancelled``.

    The interview is kept (as cancelled), the application status is left as
    it is, and the candidate hears about it in Telegram when linked.
    """
    lang = profile.language_code
    with SessionLocal() as db:
        user, interview, error = _load_reschedulable(db, profile, interview_id, page)
        if error is not None:
            return error
        application = interview.candidate
        if not confirmed:
            text = t(
                lang,
                "iv_cancel_confirm",
                name=html.escape(application.name or "—"),
                position=html.escape(application.job.position),
                date=notifier.format_date(interview.scheduled_at, with_time=True),
            )
            return Reply(
                text,
                [
                    [{"text": t(lang, "btn_iv_cancel_confirm"), "callback_data": f"hr:ivxok:{interview.id}:{page}"}],
                    [{"text": t(lang, "btn_keep"), "callback_data": f"hr:app:{application.id}:{page}"}],
                ],
            )
        interview_crud.update_interview(db, interview, InterviewUpdate(status=InterviewStatus.CANCELLED))
        audit.record(
            db,
            audit.AuditAction.UPDATE_INTERVIEW,
            resource_type=audit.AuditResource.INTERVIEW,
            resource_id=interview_id,
            actor=user,
            details={"fields": ["status"], "status": InterviewStatus.CANCELLED.value, "via": "telegram"},
        )
        logger.info("Interview cancelled from Telegram: interview_id=%s user_id=%s", interview_id, user.id)
        return _card_after_change(db, user, lang, application.id, page, t(lang, "iv_cancelled"))

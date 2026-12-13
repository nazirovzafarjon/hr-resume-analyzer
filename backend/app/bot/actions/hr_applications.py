"""HR application lists: /new, status filters, jobs picker, search and the card."""

from __future__ import annotations

import html

from sqlalchemy import func, or_
from sqlalchemy.orm import contains_eager

from app.bot.actions import clock
from app.bot.actions.candidate import (
    _candidate_for,
    applications_page,
)
from app.bot.actions.common import (
    HR_ROLE,
    PAGE_SIZE,
    Buttons,
    Reply,
    _button,
    _cancel_input,
    _not_hr,
    home_row,
)
from app.bot.texts import (
    hr_action_label,
    hr_status_label,
    t,
)
from app.core.database import SessionLocal
from app.models.application import AnalysisStatus, Application, ApplicationStatus
from app.models.interview import Interview, InterviewStatus
from app.models.job import Job
from app.models.telegram_link import TelegramAccountKind
from app.services.telegram import linking, notifier
from app.services.telegram.linking import TelegramProfile

# ---------------------------------------------------------------------------
# HR: application lists -- /new (phase 3), filters, jobs and search (phase 8)
# ---------------------------------------------------------------------------


def _hr_for(db, profile: TelegramProfile):
    """The active, verified HR user linked to this Telegram user, or ``None``.

    The bot is the HR workspace: an HR user (admins included) only ever sees
    applications to the jobs they own here, never the organisation-wide scope.
    """
    for link in linking.links_for_telegram_user(db, profile.telegram_user_id):
        if link.kind == TelegramAccountKind.HR:
            user = linking.owner_of(db, link)
            if user is not None and user.is_active and user.is_email_verified:
                return user
    return None


#: List filters, in button order (phase 8). ``all`` includes withdrawn ones.
HR_FILTERS = ("new", "reviewing", "shortlisted", "interview", "hired", "rejected", "all")
#: Shortest search text the bot accepts.
MIN_SEARCH = 2
#: Most applications one "analyse the new ones" tap sends to the AI.
BULK_ANALYSIS_LIMIT = 50


def _owned_applications(db, owner_id: int):
    return (
        db.query(Application)
        .join(Application.job)
        .filter(Job.owner_id == owner_id)
        .options(contains_eager(Application.job))
    )


def _filter_label(lang: str | None, key: str) -> str:
    return t(lang, "filter_all") if key == "all" else hr_status_label(lang, key)


def _analysable_count(db, owner_id: int, job_id: int | None) -> int:
    from app.services.ai import batch as auto_analyze

    return auto_analyze.get_available_new_count(db, owner_id, job_id=job_id)


def hr_list(
    profile: TelegramProfile,
    status_filter: str = "new",
    job_id: int = 0,
    page: int = 0,
    query: str | None = None,
) -> Reply:
    """HR applications, filtered by status and job, or found by a search.

    Only applications to the HR user's own jobs. ``job_id=0`` means every job;
    with ``query`` the status and job filters are ignored and the name or
    email is searched instead.
    """
    lang = profile.language_code
    if status_filter not in HR_FILTERS:
        status_filter = "new"
    query = (query or "").strip() or None
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        rows_query = _owned_applications(db, user.id)
        job = None
        if query:
            # "%" and "_" typed by the HR user are literal characters, not wildcards.
            escaped = query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            rows_query = rows_query.filter(
                or_(
                    func.lower(Application.name).like(like, escape="\\"),
                    func.lower(Application.email).like(like, escape="\\"),
                )
            )
        else:
            if status_filter != "all":
                rows_query = rows_query.filter(Application.application_status == ApplicationStatus(status_filter))
            if job_id:
                job = db.query(Job).filter(Job.id == job_id, Job.owner_id == user.id).one_or_none()
                if job is None:
                    job_id = 0
                else:
                    rows_query = rows_query.filter(Application.job_id == job_id)
        total = rows_query.count()
        pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
        page = min(max(page, 0), pages - 1)
        chunk = (
            rows_query.order_by(Application.submitted_at.desc(), Application.id.desc())
            .offset(page * PAGE_SIZE)
            .limit(PAGE_SIZE)
            .all()
        )
        rows = [
            (
                a.id,
                a.name or "—",
                a.job.position,
                a.job.company_name,
                a.submitted_at,
                _current_status(a),
                round(a.ai_score) if a.analysis_status == AnalysisStatus.COMPLETED and a.ai_score is not None else None,
            )
            for a in chunk
        ]
        analysable = 0
        if not query and status_filter == "new":
            analysable = _analysable_count(db, user.id, job_id or None)
        job_line = (
            t(lang, "hr_list_job", position=html.escape(job.position), company=html.escape(job.company_name))
            if job is not None
            else None
        )

    title = t(lang, "btn_search") if query else _filter_label(lang, status_filter)
    lines = [t(lang, "hr_list_header", title=title, total=str(total), page=str(page + 1), pages=str(pages))]
    if query:
        lines.append(t(lang, "hr_list_search", query=html.escape(query)))
    if job_line:
        lines.append(job_line)
    lines.append("")
    if not rows:
        lines.append(t(lang, "hr_list_empty"))

    buttons: Buttons = []
    for number, (app_id, name, position, company, submitted, status, score) in enumerate(rows, start=page * PAGE_SIZE + 1):
        extra = f" · 🤖 {score}%" if score is not None else ""
        # The status is only news when the list mixes statuses.
        shown_status = f" · {hr_status_label(lang, status)}" if query or status_filter == "all" else ""
        lines.append(
            f"{number}. <b>{html.escape(name)}</b>{extra}\n"
            f"    {html.escape(position)} — {html.escape(company)} · {notifier.format_date(submitted)}{shown_status}"
        )
        buttons.append([{"text": f"{number}. {name[:48]}", "callback_data": f"hr:app:{app_id}:{page}"}])

    nav = []
    here = "hr:sr:{}" if query else f"hr:ls:{status_filter}:{job_id}:{{}}"
    if page > 0:
        nav.append({"text": t(lang, "btn_prev"), "callback_data": here.format(page - 1)})
    if page < pages - 1:
        nav.append({"text": t(lang, "btn_next"), "callback_data": here.format(page + 1)})
    if nav:
        buttons.append(nav)

    if analysable:
        buttons.append(
            [
                {
                    "text": t(lang, "btn_analyze_all", count=str(min(analysable, BULK_ANALYSIS_LIMIT))),
                    "callback_data": f"hr:aiall:{job_id}",
                }
            ]
        )
    if not query:
        filters = [
            {
                "text": f"{'• ' if key == status_filter else ''}{_filter_label(lang, key)}",
                "callback_data": f"hr:ls:{key}:{job_id}:0",
            }
            for key in HR_FILTERS
        ]
        buttons += [filters[i : i + 4] for i in range(0, len(filters), 4)]
        buttons.append(
            [
                {"text": t(lang, "btn_pick_job"), "callback_data": f"hr:jobs:{status_filter}"},
                {"text": t(lang, "btn_search"), "callback_data": "hr:find"},
            ]
        )
        # A list narrowed to one job leads back to that job's card.
        back = _button(lang, "btn_to_job", f"hr:job:{job_id}:0") if job is not None else None
        buttons.append(home_row(lang, HR_ROLE, back))
    else:
        buttons.append(home_row(lang, HR_ROLE, _button(lang, "btn_back", "hr:ls:all:0:0")))
    return Reply("\n".join(lines), buttons)


def hr_new_page(profile: TelegramProfile, page: int = 0) -> Reply:
    """``/new``: the unreviewed applications to the HR's jobs."""
    return hr_list(profile, "new", 0, page)


def applications_entry(profile: TelegramProfile) -> Reply:
    """``/applications``: the HR list for HR users, the own list for candidates.

    A Telegram user linked to both gets the HR list with a way to their own.
    """
    with SessionLocal() as db:
        is_hr = _hr_for(db, profile) is not None
        is_candidate = _candidate_for(db, profile) is not None
    if not is_hr:
        return applications_page(profile, 0)
    reply = hr_list(profile, "all")
    if is_candidate:
        # Above the closing "Main menu" row.
        reply.buttons.insert(
            len(reply.buttons) - 1,
            [{"text": t(profile.language_code, "btn_my_candidate_apps"), "callback_data": "apps:0"}],
        )
    return reply


def hr_jobs_picker(profile: TelegramProfile, status_filter: str = "new") -> Reply:
    """The HR's own jobs, newest first, to narrow the list to one of them."""
    lang = profile.language_code
    if status_filter not in HR_FILTERS:
        status_filter = "new"
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        jobs = (
            db.query(Job.id, Job.position, Job.company_name, func.count(Application.id))
            .outerjoin(Application, Application.job_id == Job.id)
            .filter(Job.owner_id == user.id)
            .group_by(Job.id, Job.position, Job.company_name)
            .order_by(Job.id.desc())
            .limit(30)
            .all()
        )
    if not jobs:
        back = _button(lang, "btn_back", f"hr:ls:{status_filter}:0:0")
        return Reply(t(lang, "hr_jobs_empty"), [home_row(lang, HR_ROLE, back)])
    buttons: Buttons = [
        [
            {
                "text": f"{position[:36]} — {company[:20]} ({count})",
                "callback_data": f"hr:ls:{status_filter}:{job_id}:0",
            }
        ]
        for job_id, position, company, count in jobs
    ]
    buttons.append([{"text": t(lang, "btn_all_jobs"), "callback_data": f"hr:ls:{status_filter}:0:0"}])
    # Back to the list exactly as it was (the handler remembers it).
    buttons.append(home_row(lang, HR_ROLE, _button(lang, "btn_back", "hr:back:0")))
    return Reply(t(lang, "hr_jobs_header"), buttons)


def hr_search_prompt(profile: TelegramProfile) -> Reply:
    """Ask for the search text; the next text message is the answer."""
    lang = profile.language_code
    with SessionLocal() as db:
        if _hr_for(db, profile) is None:
            return _not_hr(lang)
    return Reply(t(lang, "hr_search_prompt"), _cancel_input(lang), awaiting_input=True)


def hr_search(profile: TelegramProfile, text: str, page: int = 0) -> Reply:
    """Applications whose applicant name or email contains ``text``."""
    lang = profile.language_code
    query = " ".join((text or "").split())[:100]
    if len(query) < MIN_SEARCH:
        return Reply(t(lang, "hr_search_short"), _cancel_input(lang), awaiting_input=True)
    return hr_list(profile, page=page, query=query)


def _ai_line(lang: str | None, application: Application) -> str:
    state = application.analysis_status
    if state == AnalysisStatus.COMPLETED:
        return t(lang, "hr_ai_score", score=str(round(application.ai_score or 0)))
    if state == AnalysisStatus.ANALYZING:
        return t(lang, "hr_ai_running")
    if state == AnalysisStatus.FAILED:
        return t(lang, "hr_ai_failed")
    return t(lang, "hr_ai_none")


def _owned_application(db, user, application_id: int) -> Application | None:
    """The application if it belongs to one of the HR user's own jobs."""
    return (
        db.query(Application)
        .join(Application.job)
        .filter(Application.id == application_id, Job.owner_id == user.id)
        .options(contains_eager(Application.job))
        .one_or_none()
    )


def _current_status(application: Application) -> str:
    return ApplicationStatus(application.application_status or ApplicationStatus.NEW).value


def _hr_card(lang: str | None, application: Application, page: int, notice: str | None = None) -> Reply:
    """Applicant, status, AI match and the status buttons (phase 4)."""
    status = _current_status(application)
    lines = []
    if notice:
        lines += [notice, ""]
    lines += [
        f"👤 <b>{html.escape(application.name or '—')}</b>",
        f"✉️ {html.escape(application.email or '—')}",
        "",
        f"<b>{html.escape(application.job.position)}</b> — {html.escape(application.job.company_name)}",
        t(lang, "app_submitted", date=notifier.format_date(application.submitted_at, with_time=True)),
        t(lang, "hr_app_status", status=hr_status_label(lang, status)),
        _ai_line(lang, application),
    ]
    upcoming = _next_interview(application)
    if upcoming is not None:
        lines.append(t(lang, "app_next_interview", date=notifier.format_date(upcoming.scheduled_at, with_time=True)))

    buttons: Buttons = []
    if status not in _CLOSED_STATUSES:
        buttons.append(
            [{"text": t(lang, "btn_schedule"), "callback_data": f"hr:iv:{application.id}:{page}"}]
        )
    if upcoming is not None:
        # Manage the next interview (phase 7); cancelling stays possible on
        # closed applications too.
        row = [{"text": t(lang, "btn_iv_cancel"), "callback_data": f"hr:ivx:{upcoming.id}:{page}"}]
        if status not in _CLOSED_STATUSES:
            row.insert(0, {"text": t(lang, "btn_reschedule"), "callback_data": f"hr:rs:{upcoming.id}:{page}"})
        buttons.append(row)
    # Resume, form answers and the AI analysis (phase 8).
    buttons.append(
        [
            {"text": t(lang, "btn_resume"), "callback_data": f"hr:cv:{application.id}:{page}"},
            {"text": t(lang, "btn_form"), "callback_data": f"hr:fa:{application.id}:{page}"},
        ]
    )
    state = application.analysis_status
    if state == AnalysisStatus.COMPLETED:
        buttons.append(
            [
                {"text": t(lang, "btn_ai_summary"), "callback_data": f"hr:aix:{application.id}:{page}"},
                {"text": t(lang, "btn_ai_rerun"), "callback_data": f"hr:air:{application.id}:{page}"},
            ]
        )
    elif state != AnalysisStatus.ANALYZING:
        buttons.append([{"text": t(lang, "btn_ai_start"), "callback_data": f"hr:ai:{application.id}:{page}"}])
    # A withdrawn application is the candidate's decision: HR cannot move it.
    if status != ApplicationStatus.WITHDRAWN.value:
        targets = [target for target in HR_TARGETS if target.value != status]
        actions_row = [
            {
                "text": hr_action_label(lang, target.value),
                "callback_data": f"hr:set:{application.id}:{target.value}:{page}",
            }
            for target in targets
        ]
        buttons += [actions_row[i : i + 2] for i in range(0, len(actions_row), 2)]
    site = notifier.site_button(lang, "btn_open_crm", f"/applications/{application.id}", HR_ROLE)
    if site:
        buttons.append([site])
    buttons.append(_back_to_list(lang, page))
    return Reply("\n".join(lines), buttons)


def hr_application_detail(profile: TelegramProfile, application_id: int, page: int = 0) -> Reply:
    """One application to the HR's own job: applicant, status and AI match."""
    lang = profile.language_code
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        # Scoped to the HR's own jobs: another owner's application id finds nothing.
        application = _owned_application(db, user, application_id)
        if application is None:
            return Reply(t(lang, "app_not_found"), [_back_to_list(lang, page)])
        return _hr_card(lang, application, page)


def _back_to_list(lang: str | None, page: int) -> list[dict[str, str]]:
    """Back to the list the card was opened from (the handler remembers it), and the menu."""
    return home_row(lang, HR_ROLE, _button(lang, "btn_back", f"hr:back:{page}"))


def _back_to_card(lang: str | None, application_id: int, page: int) -> list[dict[str, str]]:
    """Back to the application's card, and the menu."""
    return home_row(lang, HR_ROLE, _button(lang, "btn_to_card", f"hr:app:{application_id}:{page}"))


def _load_owned(db, profile: TelegramProfile, application_id: int, page: int):
    """``(user, application, None)`` or ``(None, None, error reply)``."""
    lang = profile.language_code
    user = _hr_for(db, profile)
    if user is None:
        return None, None, _not_hr(lang)
    application = _owned_application(db, user, application_id)
    if application is None:
        return None, None, Reply(t(lang, "app_not_found"), [_back_to_list(lang, page)])
    return user, application, None


def _card_after_change(db, user, lang: str | None, application_id: int, page: int, notice: str) -> Reply:
    """The application card, re-read after a change (it may be gone by now)."""
    application = _owned_application(db, user, application_id)
    if application is None:
        return Reply(t(lang, "app_not_found"), [_back_to_list(lang, page)])
    return _hr_card(lang, application, page, notice=notice)


#: Statuses HR can set from the bot, in button order. ``new`` is never a
#: target and ``withdrawn`` belongs to the candidate.
HR_TARGETS = (
    ApplicationStatus.REVIEWING,
    ApplicationStatus.SHORTLISTED,
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.HIRED,
    ApplicationStatus.REJECTED,
)

#: Statuses that end the process: no new interviews for them.
_CLOSED_STATUSES = {
    ApplicationStatus.WITHDRAWN.value,
    ApplicationStatus.HIRED.value,
    ApplicationStatus.REJECTED.value,
}


def _next_interview(application: Application) -> Interview | None:
    """The application's soonest upcoming interview that is still ahead."""
    now = clock.now()
    upcoming = [
        interview
        for interview in application.interviews or []
        if interview.status == InterviewStatus.UPCOMING and clock.as_utc(interview.scheduled_at) > now
    ]
    return min(upcoming, key=lambda interview: clock.as_utc(interview.scheduled_at), default=None)

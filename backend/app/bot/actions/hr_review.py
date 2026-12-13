"""HR review of one application: resume, form answers, AI analysis and status changes."""

from __future__ import annotations

import html
import logging

from app.bot.actions.common import (
    HR_ROLE,
    Buttons,
    Reply,
    _button,
    _not_hr,
    home_row,
)
from app.bot.actions.hr_applications import (
    BULK_ANALYSIS_LIMIT,
    HR_TARGETS,
    _analysable_count,
    _back_to_card,
    _back_to_list,
    _card_after_change,
    _current_status,
    _hr_card,
    _hr_for,
    _load_owned,
    _owned_application,
)
from app.bot.texts import (
    hr_status_label,
    t,
)
from app.core.database import SessionLocal
from app.crud import application as application_crud
from app.models.application import AnalysisStatus, ApplicationStatus
from app.models.job import Job
from app.schemas.application import ApplicationUpdate
from app.services import audit
from app.services.telegram.linking import TelegramProfile

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HR: resume, form answers and AI analysis (phase 8)
# ---------------------------------------------------------------------------


def hr_resume(profile: TelegramProfile, application_id: int, page: int = 0) -> Reply:
    """The CV as a document (``Reply.document``), or why there is none."""
    from app.services import resume_file

    lang = profile.language_code
    with SessionLocal() as db:
        _, application, error = _load_owned(db, profile, application_id, page)
        if error is not None:
            return error
        try:
            resume = resume_file.get_resume_file(application)
        except resume_file.ResumeUnavailableError:
            return Reply(t(lang, "resume_missing"))
        caption = t(
            lang,
            "resume_caption",
            name=html.escape(application.name or "—"),
            position=html.escape(application.job.position),
        )
    return Reply(caption, document=(resume.content, resume.filename))


#: Longest piece of one answer or analysis item shown in a message.
_ITEM_LIMIT = 300
#: Stay well below Telegram's 4096-character message limit.
_MESSAGE_LIMIT = 3800


def _clip(text: str, limit: int = _ITEM_LIMIT) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fit(lines: list[str]) -> str:
    text = "\n".join(lines)
    return text if len(text) <= _MESSAGE_LIMIT else text[: _MESSAGE_LIMIT - 1] + "…"


def hr_form_answers(profile: TelegramProfile, application_id: int, page: int = 0) -> Reply:
    """Every answer the applicant submitted through the job's form."""
    lang = profile.language_code
    with SessionLocal() as db:
        _, application, error = _load_owned(db, profile, application_id, page)
        if error is not None:
            return error
        response = application.application_response
        answers = (response.responses if response is not None else None) or []
        lines = [
            t(
                lang,
                "form_header",
                name=html.escape(application.name or "—"),
                position=html.escape(application.job.position),
            ),
            "",
        ]
        shown = 0
        for answer in answers:
            if not isinstance(answer, dict) or answer.get("type") == "file":
                continue
            label = str(answer.get("label") or answer.get("key") or "").strip()
            if not label:
                continue
            value = answer.get("value")
            if isinstance(value, list):
                value = ", ".join(str(item) for item in value)
            elif isinstance(value, bool):
                value = "✓" if value else "✗"
            rendered = _clip(value) if value not in (None, "") else "—"
            lines.append(f"<b>{html.escape(_clip(label, 120))}</b>\n{html.escape(rendered)}")
            shown += 1
        if not shown:
            lines.append(t(lang, "form_empty"))
    return Reply(_fit(lines), [_back_to_card(lang, application_id, page)])


def hr_analysis_summary(profile: TelegramProfile, application_id: int, page: int = 0) -> Reply:
    """The stored AI analysis: match, recommendation, summary, strengths, gaps, risks.

    Reads PostgreSQL only; it never calls the AI provider.
    """
    from app.services import application_analysis

    lang = profile.language_code
    with SessionLocal() as db:
        _, application, error = _load_owned(db, profile, application_id, page)
        if error is not None:
            return error
        analysis = application_analysis.stored_analysis(application)
        heading = t(
            lang,
            "ai_summary_title",
            name=html.escape(application.name or "—"),
            position=html.escape(application.job.position),
        )
        completed = application.analysis_status == AnalysisStatus.COMPLETED
    back = _back_to_card(lang, application_id, page)
    if analysis is None or not completed:
        return Reply(f"{heading}\n\n{t(lang, 'ai_none')}", [back])

    lines = [heading, "", t(lang, "hr_ai_score", score=str(round(analysis.match_percentage)))]
    if analysis.ai_recommendation:
        lines.append(t(lang, "ai_recommendation", value=t(lang, f"ai_rec_{analysis.ai_recommendation}")))
    if analysis.summary:
        lines += ["", html.escape(_clip(analysis.summary, 900))]
    sections = (
        ("ai_sec_strengths", analysis.strengths or analysis.matched_requirements, 5),
        ("ai_sec_gaps", analysis.missing_requirements or analysis.weaknesses, 5),
        ("ai_sec_risks", analysis.risks, 3),
    )
    for key, items, limit in sections:
        if items:
            lines += ["", t(lang, key)] + [f"• {html.escape(_clip(item))}" for item in items[:limit]]
    if not analysis.resume_text_available:
        lines += ["", t(lang, "ai_no_resume_text")]
    buttons: Buttons = [
        [{"text": t(lang, "btn_ai_rerun"), "callback_data": f"hr:air:{application_id}:{page}"}],
        back,
    ]
    return Reply(_fit(lines), buttons)


def hr_start_analysis(
    profile: TelegramProfile, application_id: int, page: int = 0, *, force: bool = False
) -> Reply:
    """Queue an AI analysis exactly like ``POST /applications/{id}/analyze``.

    The run goes through the outbox to the AI worker; the HR user gets a
    message when it has finished. The card comes back with the outcome.
    """
    from app.services import application_analysis
    from app.services.ai import provider as ai_provider
    from app.services.ai.job_analyzer import AIServiceError

    lang = profile.language_code
    with SessionLocal() as db:
        user, application, error = _load_owned(db, profile, application_id, page)
        if error is not None:
            return error
        try:
            started = application_analysis.start_analysis(db, application, actor_id=user.id, force=force)
            notice = t(lang, "ai_started" if started else "ai_already")
            if started:
                logger.info(
                    "AI analysis requested from Telegram: application_id=%s user_id=%s force=%s",
                    application_id,
                    user.id,
                    force,
                )
        except application_analysis.AnalysisInProgressError:
            notice = t(lang, "ai_running")
        except ai_provider.AIConfigurationRequiredError:
            notice = t(lang, "ai_no_provider")
        except ai_provider.AIMonthlyLimitError:
            notice = t(lang, "ai_daily_limit", limit=str(ai_provider.platform_cv_limit() or 0))
        except AIServiceError:
            notice = t(lang, "ai_key_failed")
        db.expire_all()
        return _card_after_change(db, user, lang, application_id, page, notice)


def hr_analyze_all(profile: TelegramProfile, job_id: int = 0, *, confirmed: bool = False) -> Reply:
    """Send the new, never analysed applications to the AI in one batch.

    Same as the CRM's Auto Analyze (oldest first, at most
    ``BULK_ANALYSIS_LIMIT``): asks first, then queues the batch. One summary
    message follows when the whole batch has finished.
    """
    from app.services import outbox as outbox_service
    from app.services.ai import batch as auto_analyze
    from app.services.ai import provider as ai_provider
    from app.services.ai.job_analyzer import AIServiceError

    lang = profile.language_code
    back = home_row(lang, HR_ROLE, _button(lang, "btn_back", f"hr:ls:new:{job_id}:0"))
    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        if job_id and db.query(Job.id).filter(Job.id == job_id, Job.owner_id == user.id).first() is None:
            job_id = 0
        available = _analysable_count(db, user.id, job_id or None)
        if not available:
            return Reply(t(lang, "ai_all_none"), [back])
        count = min(available, BULK_ANALYSIS_LIMIT)
        try:
            cfg = ai_provider.resolve_for_user(db, user.id)
            ai_provider.ensure_cv_quota(db, user.id, cfg)
        except ai_provider.AIConfigurationRequiredError:
            return Reply(t(lang, "ai_no_provider"), [back])
        except ai_provider.AIMonthlyLimitError:
            limit = str(ai_provider.platform_cv_limit() or 0)
            return Reply(t(lang, "ai_daily_limit", limit=limit), [back])
        except AIServiceError:
            return Reply(t(lang, "ai_key_failed"), [back])
        remaining = ai_provider.remaining_cv_checks(db, user.id, cfg)
        if remaining is not None:
            count = min(count, remaining)

        if not confirmed:
            text = t(lang, "ai_all_confirm", count=str(count))
            if available > count:
                text += "\n" + t(lang, "ai_all_limit", limit=str(BULK_ANALYSIS_LIMIT))
            return Reply(
                text,
                [
                    [{"text": t(lang, "btn_ai_all_confirm"), "callback_data": f"hr:aiallok:{job_id}"}],
                    [{"text": t(lang, "btn_cancel"), "callback_data": f"hr:ls:new:{job_id}:0"}],
                ],
            )

        try:
            batch = auto_analyze.create_auto_analyze_batch(
                db, user, count=count, order="oldest", job_id=job_id or None
            )
        except auto_analyze.NoAvailableApplicationsError:
            return Reply(t(lang, "ai_all_none"), [back])
        selected = len(batch.application_ids)
        audit.record(
            db,
            audit.AuditAction.AI_BATCH_STARTED,
            resource_type=audit.AuditResource.AI_ANALYSIS,
            resource_id=batch.id,
            actor=user,
            details={"selected": selected, "order": "oldest", "via": "telegram"},
        )
        outbox_service.record_and_dispatch(db, event_type="dispatch_batch_analysis", payload={"batch_id": batch.id})
        logger.info("AI batch started from Telegram: batch_id=%s user_id=%s selected=%s", batch.id, user.id, selected)
    return Reply(t(lang, "ai_all_started", count=str(selected)), [back])


# ---------------------------------------------------------------------------
# HR: change the status from the bot (phase 4)
# ---------------------------------------------------------------------------

#: Final decisions ask "are you sure?" first.
CONFIRM_TARGETS = {ApplicationStatus.HIRED, ApplicationStatus.REJECTED}


def hr_set_status(
    profile: TelegramProfile,
    application_id: int,
    target: str,
    page: int = 0,
    *,
    confirmed: bool = False,
) -> Reply:
    """Move an application, exactly like ``PATCH /api/applications/{id}``.

    The same CRUD call writes the status history and queues the candidate's
    notification; the change is audited with the HR user as the actor.
    Hiring and rejecting first return a confirmation card.
    """
    lang = profile.language_code
    try:
        status = ApplicationStatus(target)
    except ValueError:
        return Reply(t(lang, "error"), [home_row(lang, HR_ROLE)])
    if status not in HR_TARGETS:
        return Reply(t(lang, "error"), [home_row(lang, HR_ROLE)])

    with SessionLocal() as db:
        user = _hr_for(db, profile)
        if user is None:
            return _not_hr(lang)
        application = _owned_application(db, user, application_id)
        if application is None:
            return Reply(t(lang, "app_not_found"), [_back_to_list(lang, page)])
        current = _current_status(application)
        if current == ApplicationStatus.WITHDRAWN.value:
            return _hr_card(lang, application, page)
        if current == status.value:
            # A second tap on an old keyboard: nothing to change.
            return _hr_card(lang, application, page)

        label = hr_status_label(lang, status.value)
        if status in CONFIRM_TARGETS and not confirmed:
            text = t(
                lang,
                "hr_confirm",
                name=html.escape(application.name or "—"),
                position=html.escape(application.job.position),
                status=label,
            )
            return Reply(
                text,
                [
                    [{"text": t(lang, "btn_confirm"), "callback_data": f"hr:ok:{application.id}:{status.value}:{page}"}],
                    [{"text": t(lang, "btn_cancel"), "callback_data": f"hr:app:{application.id}:{page}"}],
                ],
            )

        application = application_crud.update_application(
            db, application, ApplicationUpdate(application_status=status)
        )
        audit.record(
            db,
            audit.AuditAction.UPDATE_APPLICATION,
            resource_type=audit.AuditResource.APPLICATION,
            resource_id=application.id,
            actor=user,
            details={
                "fields": ["application_status"],
                "application_status": status.value,
                "via": "telegram",
            },
        )
        logger.info(
            "Application status changed from Telegram: application_id=%s status=%s user_id=%s",
            application.id,
            status.value,
            user.id,
        )
        return _card_after_change(db, user, lang, application_id, page, t(lang, "hr_status_set", status=label))

"""Shared by the /api/applications routers: scoped lookups and the detail response."""



from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.crud import application as application_crud
from app.crud import job as job_crud
from app.dependencies.auth import AccessScope
from app.models.application import Application
from app.models.job import Job
from app.schemas.application import (
    ApplicationDetailResponse,
)
from app.schemas.candidate_notification import CandidateNotificationInfo, CandidateUpdateInfo
from app.services import application_analysis as analysis_service

# ---------------------------------------------------------------------------
# Ownership helpers
# ---------------------------------------------------------------------------


def _get_owned_job(db: Session, job_id: int, scope: AccessScope) -> Job:
    """Return the job if it is in the caller's scope, else raise 404."""
    job = job_crud.get_job(db, job_id)
    if job is None or not scope.can_access(job.owner_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


def _get_owned_application(db: Session, application_id: int, scope: AccessScope) -> Application:
    """Return the application if its job is in the caller's scope, else raise 404."""
    application = application_crud.get_application(db, application_id)
    if application is None or not scope.can_access(application.job.owner_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )
    return application


# ---------------------------------------------------------------------------
# Build the ApplicationDetailResponse (reads stored analysis, never calls AI)
# ---------------------------------------------------------------------------


def _build_detail_response(application: Application, base_url: str = "") -> ApplicationDetailResponse:
    """Compose the full detail response for one application.

    Reads the stored AI analysis from PostgreSQL (no provider call), the
    submitted form answers, a browser-usable resume URL and the candidate's
    interviews.
    """
    from app.schemas.application import ApplicantAnswer, ApplicationInterviewSummary

    # Stored analysis (None when not yet analysed or data is unreadable).
    analysis = analysis_service.stored_analysis(application)

    # Submitted form answers from the public application form.
    response = application.application_response
    raw_answers = (response.responses if response is not None else None) or []
    answers: list[ApplicantAnswer] = []
    for ans in raw_answers:
        if not isinstance(ans, dict):
            continue
        answers.append(
            ApplicantAnswer(
                field_id=str(ans.get("field_id") or ans.get("id") or ""),
                key=str(ans.get("key") or ""),
                label=str(ans.get("label") or ""),
                type=str(ans.get("type") or ""),
                value=ans.get("value"),
            )
        )

    # The CV is only served through the authenticated endpoint below; this is
    # its API path (relative to the API base), never a filesystem location.
    resume_url = f"/applications/{application.id}/resume" if application.resume_path else None

    # Interview summaries (lightweight, avoids loading all interview details).
    interviews: list[ApplicationInterviewSummary] = [
        ApplicationInterviewSummary(
            id=interview.id,
            interviewer=interview.interviewer,
            scheduled_at=interview.scheduled_at,
            status=interview.status,
            notes=interview.notes,
        )
        for interview in (application.interviews or [])
    ]

    return ApplicationDetailResponse(
        id=application.id,
        job_id=application.job_id,
        name=application.name,
        email=application.email,
        resume_path=application.resume_path,
        ai_score=application.ai_score,
        application_status=application.application_status,
        analysis_status=application.analysis_status,
        analysis_error=application.analysis_error,
        analysis_started_at=application.analysis_started_at,
        hiring_status=application.hiring_status,
        interview_status=application.interview_status,
        is_candidate=application.is_candidate,
        candidate_at=application.candidate_at,
        source=application.source,
        candidate_notified_at=application.candidate_notified_at,
        candidate_notification=(
            CandidateNotificationInfo.model_validate(application.candidate_notification)
            if application.candidate_notification is not None
            else None
        ),
        candidate_update=(
            CandidateUpdateInfo.model_validate(application.candidate_update)
            if application.candidate_update is not None
            else None
        ),
        created_at=application.created_at,
        submitted_at=application.submitted_at,
        company_name=application.job.company_name,
        position=application.job.position,
        resume_url=resume_url,
        responses=answers,
        analysis=analysis,
        interviews=interviews,
    )

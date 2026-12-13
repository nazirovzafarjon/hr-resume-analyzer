"""Test helpers that need the database (kept out of the pure-data payloads)."""

from app.core.database import SessionLocal
from app.models.application import Application

#: ``(address, code)`` of every email-change code "sent" in the current test
#: (filled by the conftest mock of ``send_email_change_code_email``).
EMAIL_CHANGE_CODES: list[tuple[str, str]] = []


def set_application_fields(application_id: int, **fields) -> None:
    """Write server-managed columns (``resume_path``, ``ai_score``, ...) directly.

    The API never accepts them from a client, so tests that need an
    application with a stored CV or an AI result set them here.
    """
    with SessionLocal() as db:
        application = db.get(Application, application_id)
        assert application is not None, application_id
        for name, value in fields.items():
            setattr(application, name, value)
        db.commit()

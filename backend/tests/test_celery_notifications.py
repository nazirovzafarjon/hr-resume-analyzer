"""Tests for Celery email task."""

from unittest.mock import patch

from app.services.email import EmailDeliveryResult
from app.tasks.notifications import send_email_task


def test_send_email_task_verification_code():
    """Verify send_email_task delivers verification code emails."""
    with patch(
        "app.services.email.send_verification_code_email",
        return_value=EmailDeliveryResult(success=True, message_id="msg_test_123"),
    ):
        result = send_email_task.apply(
            kwargs={
                "email_type": "verification_code",
                "recipient": "hr@example.com",
                "code": "123456",
            }
        ).result

    assert result["status"] == "delivered"
    assert result["recipient"] == "hr@example.com"
    assert result["message_id"] == "msg_test_123"


def test_send_email_task_unsupported_type():
    """Verify unsupported email type reports failure cleanly without raising."""
    result = send_email_task.apply(
        kwargs={
            "email_type": "non_existent_type",
            "recipient": "test@example.com",
        }
    ).result

    assert result["status"] == "unsupported_type"

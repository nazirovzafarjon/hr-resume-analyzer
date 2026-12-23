"""Tenant isolation: one tenant can never reach another tenant's data.

Unlike the scenario tests in ``test_authorization.py`` (hand-picked calls),
this suite is driven by the application's own OpenAPI schema, so a new
endpoint is covered the day it is added, or this suite fails until someone
decides how it is scoped:

1. **Inventory**: every ``/api`` operation must fall in a known class
   (admin, candidate, public, path-scoped, or listed below as "takes no
   foreign id" / "foreign id checked"). An unclassified operation fails.
2. **Path IDOR matrix**: every operation with an id in its path, called by
   HR B (or candidate B) with HR A's (candidate A's) id, answers 404/403,
   and afterwards A's resources are unchanged.
3. **Foreign ids in query/body**: HR B passing A's job/application id in a
   query or body is refused, and no batch or interview is created for B.
4. **Lists**: HR B's and candidate B's lists show none of A's records.
5. **Admin scope**: every ``/api/admin`` and ``/api/users`` operation
   refuses an HR session, including a superuser signed in to the HR
   workspace.
"""

from __future__ import annotations

import io
import re
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.core.security import create_access_token
from app.main import app
from app.models.analysis_batch import AnalysisBatch, AnalysisBatchStatus
from app.models.interview import Interview
from app.models.notification import Notification
from app.services.export_service import RESOURCE_COLUMNS
from tests.payloads import APPLICATION_PAYLOAD, INTERVIEW_PAYLOAD, JOB_PAYLOAD
from tests.test_candidate_portal import FIELDS, _apply, _candidate, _only_application
from tests.test_job_drafts import INPUT_DRAFT

DENIED = {403, 404}
_PARAM = re.compile(r"\{(\w+)\}")
_METHODS = ("get", "post", "put", "patch", "delete")

# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------

#: Operations without an id in the path that only ever act on the caller's
#: own data (or on no tenant data at all). Reviewed by hand: a new entry
#: here is a statement that the endpoint takes no other tenant's id.
NO_FOREIGN_ID = {
    # HR, own data only
    ("get", "/api/applications/auto-analyze/available"),  # job_id checked below too
    ("get", "/api/dashboard/analytics"),
    ("get", "/api/dashboard/overview"),
    ("get", "/api/dashboard/recent-jobs"),
    ("get", "/api/dashboard/recent-leads"),
    ("get", "/api/interviews"),
    ("get", "/api/interviews/stats"),
    ("get", "/api/job-drafts"),
    ("post", "/api/job-drafts"),
    ("get", "/api/jobs"),
    ("post", "/api/jobs"),
    ("post", "/api/jobs/analyze"),
    ("post", "/api/jobs/requirement-file"),
    ("get", "/api/notifications"),
    ("post", "/api/notifications/read-all"),
    ("delete", "/api/notifications/read"),
    ("get", "/api/notifications/summary"),
    ("get", "/api/support/conversations"),
    ("post", "/api/support/conversations"),
    ("get", "/api/support/stream"),
    ("get", "/api/support/unread-count"),
    ("get", "/api/telegram/hr/link"),
    ("delete", "/api/telegram/hr/link"),
    ("post", "/api/telegram/hr/link-token"),
    ("post", "/api/translations/translate-analysis"),  # translates the posted payload only
    # Candidate, own data only
    ("get", "/api/candidate/applications"),
    ("post", "/api/candidate/applications/claim"),  # signed link token, see test_candidate_portal
    ("get", "/api/candidate/dashboard"),
    ("get", "/api/candidate/interviews"),
    ("get", "/api/candidate/profile"),
    ("patch", "/api/candidate/profile"),
    ("post", "/api/candidate/profile/email/confirm"),
    ("delete", "/api/candidate/profile/email/pending"),
    ("post", "/api/candidate/profile/image"),
    ("delete", "/api/candidate/profile/image"),
    ("patch", "/api/candidate/profile/password"),
    ("post", "/api/candidate/profile/delete"),
    ("get", "/api/candidate/support/conversations"),
    ("post", "/api/candidate/support/conversations"),
    ("get", "/api/candidate/support/stream"),
    ("get", "/api/candidate/support/unread-count"),
    ("get", "/api/telegram/candidate/link"),
    ("delete", "/api/telegram/candidate/link"),
    ("post", "/api/telegram/candidate/link-token"),
}

#: Operations that take another tenant's id in the query or body; each one
#: has a case in ``TestForeignIdsInQueryAndBody``.
FOREIGN_ID_CHECKED = {
    ("get", "/api/applications"),
    ("post", "/api/applications"),
    ("post", "/api/applications/auto-analyze"),
    ("post", "/api/applications/parse-cv"),
    ("post", "/api/applications/from-cv"),
    ("post", "/api/interviews"),
    ("post", "/api/exports"),
}

#: No signed-in tenant: sign-in flows, signed tokens, webhooks, public forms.
PUBLIC_PREFIXES = ("/api/auth/", "/api/candidate/auth/", "/api/public/", "/api/webhooks/")
PUBLIC_OPERATIONS = {("post", "/api/telegram/webapp/session")}  # Telegram-signed initData

ADMIN_PREFIXES = ("/api/admin/", "/api/users")


def _operations() -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (method, path, op)
        for path, ops in sorted(app.openapi()["paths"].items())
        if path.startswith("/api/")
        for method, op in ops.items()
        if method in _METHODS
    ]


def _path_params(path: str) -> list[str]:
    return _PARAM.findall(path)


def _classify(method: str, path: str) -> str | None:
    key = (method, path)
    if path.startswith(ADMIN_PREFIXES) or path == "/api/users":
        return "admin"
    if path.startswith(PUBLIC_PREFIXES) or key in PUBLIC_OPERATIONS:
        return "public"
    if _path_params(path):
        return "candidate-path" if path.startswith("/api/candidate/") else "hr-path"
    if key in NO_FOREIGN_ID:
        return "own-only"
    if key in FOREIGN_ID_CHECKED:
        return "foreign-id"
    return None


def test_every_api_operation_has_a_tenant_scope():
    unclassified = [f"{m.upper()} {p}" for m, p, _ in _operations() if _classify(m, p) is None]
    assert not unclassified, (
        "New endpoint(s) without a tenant-isolation decision. Add each to NO_FOREIGN_ID "
        "(acts on the caller only) or FOREIGN_ID_CHECKED (+ a case in "
        f"TestForeignIdsInQueryAndBody) in tests/test_tenant_isolation.py: {unclassified}"
    )


def test_inventory_has_no_stale_entries():
    live = {(m, p) for m, p, _ in _operations()}
    stale = sorted((NO_FOREIGN_ID | FOREIGN_ID_CHECKED | PUBLIC_OPERATIONS) - live)
    assert not stale, f"Endpoints listed in the inventory no longer exist: {stale}"


# ---------------------------------------------------------------------------
# World: HR A + candidate A own one of everything; HR B and candidate B probe
# ---------------------------------------------------------------------------


def _hr_session(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(subject=user_id)}"}


@pytest.fixture
def world(client, user, other_user, db_session):
    a = user["headers"]
    job = client.post(
        "/api/jobs", json={**JOB_PAYLOAD, "application_form": {"fields": FIELDS}}, headers=a
    )
    assert job.status_code == 201, job.text
    job = job.json()

    cand_a = _candidate(client, "cand-a@example.com")
    cand_b = _candidate(client, "cand-b@example.com")
    assert _apply(client, job, cand_a["email"], cand_a["headers"]).status_code == 201
    application_id = _only_application(client, cand_a)["id"]

    interview = client.post(
        "/api/interviews", json={**INTERVIEW_PAYLOAD, "candidate_id": application_id}, headers=a
    )
    assert interview.status_code == 201, interview.text
    draft = client.post("/api/job-drafts", json=INPUT_DRAFT, headers=a)
    assert draft.status_code in (200, 201), draft.text

    hr_conversation = client.post(
        "/api/support/conversations", json={"body": "HR A needs help", "page_url": "/jobs"}, headers=a
    )
    assert hr_conversation.status_code == 201, hr_conversation.text
    cand_conversation = client.post(
        "/api/candidate/support/conversations",
        json={"body": "Candidate A needs help", "page_url": "/"},
        headers=cand_a["headers"],
    )
    assert cand_conversation.status_code == 201, cand_conversation.text

    notification = Notification(user_id=user["id"], type="job_created", data={"position": "A only"})
    batch = AnalysisBatch(
        owner_id=user["id"],
        application_ids=[application_id],
        status=AnalysisBatchStatus.RUNNING,
    )
    db_session.add_all([notification, batch])
    db_session.commit()

    ids = {
        "job_id": job["id"],
        "application_id": application_id,
        "interview_id": interview.json()["id"],
        "draft_id": draft.json()["id"],
        "batch_id": batch.id,
        "notification_id": notification.id,
        "hr_conversation_id": hr_conversation.json()["id"],
        "candidate_conversation_id": cand_conversation.json()["id"],
        "user_id": user["id"],
    }
    return {"a": user, "b": other_user, "cand_a": cand_a, "cand_b": cand_b, "ids": ids, "job": job}


def _snapshot(client, world) -> dict[str, Any]:
    """What HR A and candidate A see of their own resources."""
    a, ids = world["a"]["headers"], world["ids"]
    cand = world["cand_a"]["headers"]
    reads = {
        "job": client.get(f"/api/jobs/{ids['job_id']}", headers=a),
        "form": client.get(f"/api/jobs/{ids['job_id']}/application-form", headers=a),
        "application": client.get(f"/api/applications/{ids['application_id']}", headers=a),
        "interview": client.get(f"/api/interviews/{ids['interview_id']}", headers=a),
        "draft": client.get(f"/api/job-drafts/{ids['draft_id']}", headers=a),
        "batch": client.get(f"/api/applications/auto-analyze/{ids['batch_id']}", headers=a),
        "hr_conversation": client.get(f"/api/support/conversations/{ids['hr_conversation_id']}", headers=a),
        "notifications": client.get("/api/notifications", headers=a),
        "cand_application": client.get(f"/api/candidate/applications/{ids['application_id']}", headers=cand),
        "cand_conversation": client.get(
            f"/api/candidate/support/conversations/{ids['candidate_conversation_id']}", headers=cand
        ),
    }
    for name, response in reads.items():
        assert response.status_code == 200, f"{name}: {response.status_code} {response.text}"
    return {name: _stable(response.json()) for name, response in reads.items()}


_VOLATILE = {"updated_at", "last_seen_at", "unread_count", "unread", "read_at", "last_read_at"}


def _stable(value: Any) -> Any:
    """Drop fields a denied read may legitimately not touch but timing can."""
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# 2. Path IDOR matrix
# ---------------------------------------------------------------------------

#: Valid bodies, so a request is refused for ownership and never just for a
#: malformed body (a 422 would hide a missing ownership check).
BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("put", "/api/jobs/{job_id}"): JOB_PAYLOAD,
    ("put", "/api/jobs/{job_id}/application-form"): {"fields": FIELDS},
    ("patch", "/api/applications/{application_id}"): {"application_status": "rejected"},
    ("patch", "/api/interviews/{interview_id}"): {"status": "cancelled"},
    ("put", "/api/job-drafts/{draft_id}"): INPUT_DRAFT,
    ("post", "/api/support/conversations/{conversation_id}/messages"): {"body": "Let me in"},
    ("post", "/api/candidate/support/conversations/{conversation_id}/messages"): {"body": "Let me in"},
}


def _fill(path: str, ids: dict[str, int]) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name == "conversation_id":
            name = "candidate_conversation_id" if path.startswith("/api/candidate/") else "hr_conversation_id"
        if name not in ids:
            raise AssertionError(f"No foreign {name!r} in the world fixture for {path}; add one.")
        return str(ids[name])

    return _PARAM.sub(value, path)


def _path_operations(kind: str) -> list[tuple[str, str]]:
    return [(m, p) for m, p, _ in _operations() if _classify(m, p) == kind]


def _call(client, method: str, path: str, url: str, headers: dict[str, str]):
    body = BODIES.get((method, path))
    if method in ("get", "delete"):
        return client.request(method.upper(), url, headers=headers)
    return client.request(method.upper(), url, json=body if body is not None else {}, headers=headers)


def _assert_denied(response, method: str, path: str) -> None:
    assert response.status_code in DENIED, (
        f"{method.upper()} {path} answered {response.status_code} to another tenant "
        f"(expected 403/404): {response.text[:300]}"
    )


class TestPathIdorMatrix:
    def test_hr_b_cannot_reach_hr_a_by_id(self, client, world):
        before = _snapshot(client, world)
        b = world["b"]["headers"]
        operations = _path_operations("hr-path")
        assert len(operations) >= 20, operations  # the matrix really ran
        for method, path in operations:
            _assert_denied(_call(client, method, path, _fill(path, world["ids"]), b), method, path)
        assert _snapshot(client, world) == before, "a denied request changed HR A's data"

    def test_candidate_b_cannot_reach_candidate_a_by_id(self, client, world):
        before = _snapshot(client, world)
        b = world["cand_b"]["headers"]
        operations = _path_operations("candidate-path")
        assert operations
        for method, path in operations:
            _assert_denied(_call(client, method, path, _fill(path, world["ids"]), b), method, path)
        assert _snapshot(client, world) == before

    def test_candidate_session_cannot_use_hr_paths(self, client, world):
        cand = world["cand_a"]["headers"]  # even for the application they own
        for method, path in _path_operations("hr-path"):
            response = _call(client, method, path, _fill(path, world["ids"]), cand)
            assert response.status_code in {401, 403, 404}, f"{method.upper()} {path}: {response.status_code}"

    def test_hr_session_cannot_use_candidate_paths(self, client, world):
        a = world["a"]["headers"]  # HR A owns the job, still not the candidate
        for method, path in _path_operations("candidate-path"):
            response = _call(client, method, path, _fill(path, world["ids"]), a)
            assert response.status_code in {401, 403, 404}, f"{method.upper()} {path}: {response.status_code}"


# ---------------------------------------------------------------------------
# 3. Foreign ids in query and body
# ---------------------------------------------------------------------------


class TestForeignIdsInQueryAndBody:
    def test_hr_b_cannot_use_hr_a_ids_outside_the_path(self, client, world, db_session):
        b, ids = world["b"]["headers"], world["ids"]
        job_id, application_id = ids["job_id"], ids["application_id"]
        cases = [
            ("get", f"/api/applications?job_id={job_id}", None),
            ("post", f"/api/applications?job_id={job_id}", {**APPLICATION_PAYLOAD, "email": "m@example.com"}),
            ("post", "/api/applications/auto-analyze", {"job_id": job_id, "count": 1, "order": "oldest"}),
            ("post", "/api/applications/from-cv", {"job_id": job_id, "notify_candidate": False}),
            ("post", "/api/interviews", {**INTERVIEW_PAYLOAD, "candidate_id": application_id}),
        ]
        for method, url, body in cases:
            response = client.request(method.upper(), url, json=body, headers=b)
            # 422 is allowed only for from-cv, whose other required fields are
            # an upload token; the job is checked again when it is valid.
            allowed = DENIED | ({422} if "from-cv" in url else set())
            assert response.status_code in allowed, f"{method.upper()} {url}: {response.status_code} {response.text[:200]}"

        # "How many can I auto-analyze in this job?" answers B with nothing
        # (the same as for a job that does not exist), while A gets a real count.
        available = f"/api/applications/auto-analyze/available?job_id={job_id}"
        assert client.get(available, headers=world["a"]["headers"]).json()["count"] == 1
        foreign = client.get(available, headers=b)
        assert foreign.status_code in DENIED or foreign.json() == {"count": 0, "options": []}, foreign.text

        parse = client.post(
            f"/api/applications/parse-cv?job_id={job_id}",
            files={"file": ("cv.txt", b"Jane Doe, Python developer", "text/plain")},
            headers=b,
        )
        assert parse.status_code in DENIED, parse.text

        # Nothing was created for B on A's records.
        other_id = world["b"]["id"]
        assert db_session.scalars(select(AnalysisBatch).where(AnalysisBatch.owner_id == other_id)).all() == []
        assert db_session.scalars(select(Interview).where(Interview.hr_id == other_id)).all() == []

    def test_exports_never_contain_another_tenants_rows(self, client, world):
        b, ids = world["b"]["headers"], world["ids"]

        def export(resource: str, headers: dict[str, str]):
            return client.post(
                "/api/exports",
                json={
                    "resource": resource,
                    "format": "xlsx",
                    "columns": list(RESOURCE_COLUMNS[resource]),
                    "filters": {"job_id": ids["job_id"]},
                },
                headers=headers,
            )

        # Positive control: the same export for A does contain A's candidate.
        own = export("applications", world["a"]["headers"])
        assert own.status_code == 200, own.text
        assert "cand-a@example.com" in _xlsx_text(own.content)

        for resource in RESOURCE_COLUMNS:
            response = export(resource, b)
            if response.status_code in DENIED or (
                response.status_code == 400 and "No records" in response.text
            ):
                continue  # refused, or built from B's own (empty) scope
            assert response.status_code == 200, f"{resource}: {response.text[:200]}"
            cells = _xlsx_text(response.content)
            assert world["job"]["position"] not in cells, f"{resource} export leaks HR A's job"
            assert "cand-a@example.com" not in cells, f"{resource} export leaks HR A's candidate"


def _xlsx_text(content: bytes) -> str:
    workbook = load_workbook(io.BytesIO(content), read_only=True)
    return " ".join(
        str(value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows(values_only=True)
        for value in row
        if value is not None
    )


# ---------------------------------------------------------------------------
# 4. Lists
# ---------------------------------------------------------------------------


class TestListsStayInsideTheTenant:
    HR_LISTS = [
        "/api/jobs",
        "/api/applications",
        "/api/interviews",
        "/api/job-drafts",
        "/api/notifications",
        "/api/support/conversations",
        "/api/dashboard/recent-jobs",
        "/api/dashboard/recent-leads",
    ]

    def test_hr_b_lists_show_nothing_of_hr_a(self, client, world):
        b = world["b"]["headers"]
        markers = [world["job"]["position"], "cand-a@example.com", "HR A needs help", "A only"]
        for url in self.HR_LISTS:
            response = client.get(url, headers=b)
            assert response.status_code == 200, f"{url}: {response.text}"
            for marker in markers:
                assert marker not in response.text, f"{url} leaks {marker!r}"
        overview = client.get("/api/dashboard/overview", headers=b).json()
        assert overview["total_jobs"] == 0

    def test_candidate_b_lists_show_nothing_of_candidate_a(self, client, world):
        b = world["cand_b"]["headers"]
        for url in (
            "/api/candidate/applications",
            "/api/candidate/interviews",
            "/api/candidate/support/conversations",
            "/api/candidate/dashboard",
        ):
            response = client.get(url, headers=b)
            assert response.status_code == 200, f"{url}: {response.text}"
            assert "Candidate A needs help" not in response.text
            assert world["job"]["position"] not in response.text, f"{url} leaks candidate A's application"


# ---------------------------------------------------------------------------
# 5. Admin scope does not mix with HR scope
# ---------------------------------------------------------------------------


class TestAdminScope:
    def _sessions(self, world, db_session):
        from app.models.user import User

        superuser = db_session.get(User, world["b"]["id"])
        superuser.is_superuser = True
        db_session.commit()
        return {
            "hr": world["a"]["headers"],
            # A superuser who signed in to the HR workspace is an HR session.
            "superuser-in-hr-workspace": _hr_session(world["b"]["id"]),
        }

    def test_every_admin_operation_refuses_hr_sessions(self, client, world, db_session):
        operations = _path_operations("admin")
        assert len(operations) >= 10, operations
        for label, headers in self._sessions(world, db_session).items():
            for method, path in operations:
                url = _PARAM.sub("1", path)
                response = client.request(
                    method.upper(), url, headers=headers, **({} if method in ("get", "delete") else {"json": {}})
                )
                assert response.status_code in {401, 403}, (
                    f"{label}: {method.upper()} {path} answered {response.status_code}"
                )

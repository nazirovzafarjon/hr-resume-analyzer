"""Free tier: monthly AI CV checks (20) and AI job creations (2) on the platform provider."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import settings
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.application import Application, AnalysisStatus
from app.models.job import Job
from app.schemas.application_analysis import ApplicationAnalysis
from app.schemas.job import JobAIAnalysisResult
from app.services.ai import provider as service
from tests.test_ai_provider import URL, _save
from tests.test_auto_analyze_filters import ANALYSIS


@pytest.fixture(autouse=True)
def free_tier(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 2)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_JOB_LIMIT", 2)


def _add_runs(db_session, user_id, n, *, source="default", status="completed", kind="application", when=None):
    for _ in range(n):
        run = AIAnalysisRun(kind=kind, status=status, owner_id=user_id, source=source)
        if when is not None:
            run.created_at = when
        db_session.add(run)
    db_session.commit()


def _prev_month_dt() -> datetime:
    month_start = service._month_bounds_utc.__globals__["datetime"].now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return month_start - timedelta(days=2)


def _analyze(client, application):
    with patch(
        "app.services.application_analysis.analyze_application", new_callable=AsyncMock
    ) as analyze:
        analyze.return_value = ApplicationAnalysis(**ANALYSIS)
        response = client.post(
            f"/api/applications/{application['id']}/analyze", headers=application["headers"]
        )
    return response, analyze


def _analyze_job(client, headers, content="Acme hires a Python developer"):
    with patch("app.routers.jobs.analyze_vacancy", new_callable=AsyncMock) as analyze:
        analyze.return_value = JobAIAnalysisResult(
            company_name="Acme",
            position="Dev",
            description="Build APIs",
            required_skills="Python",
            required_experience="2+ years",
        )
        response = client.post(
            "/api/jobs/analyze", json={"content": content}, headers=headers
        )
    return response, analyze


class TestCounting:
    def test_only_this_months_successful_platform_cv_checks_count(self, db_session, user):
        uid = user["id"]
        _add_runs(db_session, uid, 1)
        _add_runs(db_session, uid, 1, status="failed")
        _add_runs(db_session, uid, 1, source="custom")
        _add_runs(db_session, uid, 1, kind="vacancy")
        _add_runs(db_session, uid, 1, when=_prev_month_dt())

        assert service.cv_checks_used_this_month(db_session, uid) == 1

    def test_only_this_months_successful_platform_job_analyses_count(self, db_session, user):
        uid = user["id"]
        _add_runs(db_session, uid, 1, kind="vacancy")
        _add_runs(db_session, uid, 1, kind="vacancy", status="failed")
        _add_runs(db_session, uid, 1, kind="vacancy", source="custom")
        _add_runs(db_session, uid, 1, kind="application")
        _add_runs(db_session, uid, 1, kind="vacancy", when=_prev_month_dt())

        assert service.job_analyses_used_this_month(db_session, uid) == 1

    def test_remaining_cv_and_job_checks(self, db_session, user):
        cfg = service.resolve_for_user(db_session, user["id"])
        assert service.remaining_cv_checks(db_session, user["id"], cfg) == 2
        assert service.remaining_job_analyses(db_session, user["id"], cfg) == 2
        _add_runs(db_session, user["id"], 5)
        _add_runs(db_session, user["id"], 3, kind="vacancy")
        assert service.remaining_cv_checks(db_session, user["id"], cfg) == 0
        assert service.remaining_job_analyses(db_session, user["id"], cfg) == 0

    def test_custom_provider_is_unlimited(self, client, db_session, user):
        _save(client, user["headers"])
        _add_runs(db_session, user["id"], 5)
        _add_runs(db_session, user["id"], 5, kind="vacancy")
        cfg = service.resolve_for_user(db_session, user["id"])

        assert service.remaining_cv_checks(db_session, user["id"], cfg) is None
        assert service.remaining_job_analyses(db_session, user["id"], cfg) is None
        service.ensure_cv_quota(db_session, user["id"], cfg)  # does not raise
        service.ensure_job_quota(db_session, user["id"], cfg)  # does not raise

    def test_zero_means_unlimited(self, monkeypatch, db_session, user):
        monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 0)
        monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_JOB_LIMIT", 0)
        _add_runs(db_session, user["id"], 50)
        _add_runs(db_session, user["id"], 10, kind="vacancy")
        cfg = service.resolve_for_user(db_session, user["id"])

        assert service.remaining_cv_checks(db_session, user["id"], cfg) is None
        assert service.remaining_job_analyses(db_session, user["id"], cfg) is None


class TestEnforcement:
    def test_manual_analysis_refused_when_limit_reached(self, client, db_session, sample_application, user):
        _add_runs(db_session, user["id"], 2)

        response, analyze = _analyze(client, sample_application)

        assert response.status_code == 429
        assert "free AI CV checks" in response.json()["detail"]
        assert analyze.await_count == 0
        db_session.expire_all()
        app = db_session.get(Application, sample_application["id"])
        assert app.analysis_status != AnalysisStatus.ANALYZING

    def test_manual_analysis_allowed_under_limit(self, client, db_session, sample_application, user):
        _add_runs(db_session, user["id"], 1)

        response, analyze = _analyze(client, sample_application)

        assert response.status_code == 200, response.text
        assert analyze.await_count == 1

    def test_background_run_marks_failed_with_reason(self, db_session, sample_application, user):
        import asyncio

        from app.services import application_analysis

        _add_runs(db_session, user["id"], 2)
        app = db_session.get(Application, sample_application["id"])
        with patch(
            "app.services.application_analysis.analyze_application", new_callable=AsyncMock
        ) as analyze:
            with pytest.raises(service.AIMonthlyLimitError):
                asyncio.run(application_analysis.run_analysis(db_session, app))

        assert analyze.await_count == 0
        assert app.analysis_status == AnalysisStatus.FAILED
        assert "free AI CV checks" in app.analysis_error

    def test_batch_leaves_applications_over_the_limit_new(self, db_session, sample_application, user):
        """They were never analysed: next month's batch must still pick them."""
        from app.crud import batch as batch_crud
        from app.tasks.ai_analysis import dispatch_batch_analysis_task

        _add_runs(db_session, user["id"], 2)
        batch = batch_crud.create_batch(
            db_session, owner_id=user["id"], application_ids=[sample_application["id"]]
        )
        dispatch_batch_analysis_task.apply(kwargs={"batch_id": batch.id})

        db_session.expire_all()
        app = db_session.get(Application, sample_application["id"])
        assert (app.analysis_status, app.analysis_error) == (AnalysisStatus.NEW, None)
        assert (batch.status.value, batch.skipped_count, batch.failed_count) == ("completed", 1, 0)
        assert "free AI CV checks" in batch.items[0].error_message

    def test_vacancy_analysis_enforces_monthly_job_limit(self, client, db_session, user):
        r1, a1 = _analyze_job(client, user["headers"])
        assert r1.status_code == 200, r1.text
        assert a1.await_count == 1

        r2, a2 = _analyze_job(client, user["headers"])
        assert r2.status_code == 200, r2.text
        assert a2.await_count == 1

        # Third AI job analysis in the same month is rejected with 429
        r3, a3 = _analyze_job(client, user["headers"])
        assert r3.status_code == 429
        assert "free AI job creations" in r3.json()["detail"]
        assert a3.await_count == 0

    def test_failed_vacancy_analysis_does_not_consume_monthly_quota(self, client, db_session, user):
        from app.services.ai.errors import AIProviderUnavailableError

        with patch("app.routers.jobs.analyze_vacancy", new_callable=AsyncMock) as analyze:
            analyze.side_effect = AIProviderUnavailableError()
            failed = client.post("/api/jobs/analyze", json={"content": "Acme hires a dev"}, headers=user["headers"])
        assert failed.status_code == 503
        assert service.job_analyses_used_this_month(db_session, user["id"]) == 0
        assert service.job_analyses_in_flight(db_session, user["id"]) == 0

        r1, _ = _analyze_job(client, user["headers"])
        r2, _ = _analyze_job(client, user["headers"])
        assert r1.status_code == 200
        assert r2.status_code == 200

    def test_deleting_jobs_does_not_reset_monthly_ai_job_quota(self, client, db_session, user):
        for _ in range(2):
            r, _ = _analyze_job(client, user["headers"])
            assert r.status_code == 200
            created = client.post(
                "/api/jobs",
                json={"company_name": "Acme", "position": "Dev"},
                headers=user["headers"],
            )
            assert created.status_code == 201
            deleted = client.delete(f"/api/jobs/{created.json()['id']}", headers=user["headers"])
            assert deleted.status_code == 204

        r3, _ = _analyze_job(client, user["headers"])
        assert r3.status_code == 429

    def test_manual_job_creation_without_ai_is_still_allowed(self, client, db_session, user):
        _add_runs(db_session, user["id"], 2, kind="vacancy")
        resp = client.post(
            "/api/jobs",
            json={"company_name": "Acme", "position": "Manual Dev"},
            headers=user["headers"],
        )
        assert resp.status_code == 201

    def test_auto_analyze_refused_when_limit_reached(self, client, db_session, sample_application, user):
        _add_runs(db_session, user["id"], 2)

        response = client.post(
            "/api/applications/auto-analyze",
            json={"count": 5, "order": "oldest"},
            headers=user["headers"],
        )

        assert response.status_code == 429

    def test_auto_analyze_selects_only_remaining_checks(self, client, db_session, user):
        job = Job(owner_id=user["id"], company_name="Acme", position="Dev")
        db_session.add(job)
        db_session.commit()
        for i in range(4):
            db_session.add(Application(job_id=job.id, name=f"A{i}", email=f"a{i}@example.com"))
        db_session.commit()
        _add_runs(db_session, user["id"], 1)  # 1 of 2 used

        response = client.post(
            "/api/applications/auto-analyze",
            json={"count": 4, "order": "oldest"},
            headers=user["headers"],
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["requested_count"] == 4
        assert body["selected_count"] == 1


class TestAntiClockTampering:
    def test_client_date_headers_cannot_bypass_monthly_quota(self, client, db_session, sample_application, user):
        _add_runs(db_session, user["id"], 2)
        _add_runs(db_session, user["id"], 2, kind="vacancy")

        # Client spoofing Date / X-Timezone headers has zero effect on server quota.
        spoofed = {
            **user["headers"],
            "Date": "Thu, 01 Jan 2099 00:00:00 GMT",
            "X-Timezone": "Pacific/Kiritimati",
        }
        cv_resp = client.post(f"/api/applications/{sample_application['id']}/analyze", headers=spoofed)
        job_resp = client.post("/api/jobs/analyze", json={"content": "Acme hires a dev"}, headers=spoofed)

        assert cv_resp.status_code == 429
        assert job_resp.status_code == 429

    def test_clock_rollback_cannot_reopen_quota_after_later_month_usage(self, db_session, user, monkeypatch):
        future_month = datetime.now(timezone.utc) + timedelta(days=45)
        _add_runs(db_session, user["id"], 2, when=future_month)
        _add_runs(db_session, user["id"], 2, kind="vacancy", when=future_month)

        # Even if the server clock is moved back to an earlier month, high-watermark
        # keeps the effective month anchored at the latest recorded platform run.
        past_clock = future_month - timedelta(days=40)
        monkeypatch.setattr(service, "_server_now_utc", lambda _db: past_clock)

        cfg = service.resolve_for_user(db_session, user["id"])
        assert service.remaining_cv_checks(db_session, user["id"], cfg) == 0
        assert service.remaining_job_analyses(db_session, user["id"], cfg) == 0


class TestSettingsStatus:
    def test_shows_usage_on_platform_provider(self, client, db_session, user):
        _add_runs(db_session, user["id"], 1)
        _add_runs(db_session, user["id"], 1, kind="vacancy")

        body = client.get(URL, headers=user["headers"]).json()

        assert body["monthly_cv_limit"] == 2
        assert body["cv_checks_used_this_month"] == 1
        assert body["monthly_job_limit"] == 2
        assert body["job_analyses_used_this_month"] == 1
        assert body["quota_resets_at"] is not None

    def test_no_limit_with_own_provider(self, client, user):
        _save(client, user["headers"])

        body = client.get(URL, headers=user["headers"]).json()

        assert body["monthly_cv_limit"] is None
        assert body["monthly_job_limit"] is None
        assert body["quota_resets_at"] is None

    def test_no_limit_shown_when_own_provider_required(self, monkeypatch, client, user):
        monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", True)

        body = client.get(URL, headers=user["headers"]).json()

        assert body["monthly_cv_limit"] is None
        assert body["monthly_job_limit"] is None


def test_gemini_sends_api_key_in_goog_header():
    from app.services.ai.transport import _build_headers

    headers = _build_headers({"provider": "gemini", "api_key": "AIza-test"})

    assert headers["x-goog-api-key"] == "AIza-test"
    assert "Authorization" not in headers


class TestInFlightAndConcurrency:
    """Runs that are still going count against the limit, and two workers can
    never both take the last free check."""

    @staticmethod
    def _applications(client, application_factory, job_id, n):
        ids = []
        for _ in range(n):
            response = application_factory(job_id)
            assert response.status_code == 201, response.text
            ids.append(response.json()["id"])
        return ids

    @staticmethod
    def _set_running(db_session, application_id, started_at=None):
        app = db_session.get(Application, application_id)
        app.analysis_status = AnalysisStatus.ANALYZING
        app.analysis_started_at = started_at or datetime.now(timezone.utc)
        db_session.commit()

    def test_running_analysis_counts_against_the_limit(self, client, db_session, application_factory, sample_job, user):
        import asyncio

        from app.services import application_analysis

        running, waiting = self._applications(client, application_factory, sample_job["id"], 2)
        _add_runs(db_session, user["id"], 1)  # 1 of 2 used ...
        self._set_running(db_session, running)  # ... and 1 more under way

        app = db_session.get(Application, waiting)
        with patch("app.services.application_analysis.analyze_application", new_callable=AsyncMock) as analyze:
            with pytest.raises(service.AIMonthlyLimitError):
                asyncio.run(application_analysis.run_analysis(db_session, app))
        assert analyze.await_count == 0
        assert app.analysis_status == AnalysisStatus.FAILED

    def test_a_run_does_not_count_against_itself(self, client, db_session, application_factory, sample_job, user):
        import asyncio

        from app.services import application_analysis

        (claimed,) = self._applications(client, application_factory, sample_job["id"], 1)
        _add_runs(db_session, user["id"], 1)
        app = db_session.get(Application, claimed)
        token = application_analysis.claim_run(app)
        db_session.commit()

        with patch("app.services.application_analysis.analyze_application", new_callable=AsyncMock) as analyze:
            analyze.return_value = ApplicationAnalysis(**ANALYSIS)
            asyncio.run(application_analysis.run_analysis(db_session, app, claimed_at=token))
        assert analyze.await_count == 1
        assert app.analysis_status == AnalysisStatus.COMPLETED

    def test_stale_runs_do_not_hold_the_limit(self, client, db_session, application_factory, sample_job, user):
        crashed, waiting = self._applications(client, application_factory, sample_job["id"], 2)
        _add_runs(db_session, user["id"], 1)
        self._set_running(db_session, crashed, datetime.now(timezone.utc) - timedelta(minutes=30))
        cfg = service.resolve_for_user(db_session, user["id"])
        assert service.remaining_cv_checks(db_session, user["id"], cfg, exclude_application_id=waiting) == 1

    def test_remaining_counts_running_ones(self, client, db_session, application_factory, sample_job, user):
        running = self._applications(client, application_factory, sample_job["id"], 1)[0]
        self._set_running(db_session, running)
        cfg = service.resolve_for_user(db_session, user["id"])
        assert service.remaining_cv_checks(db_session, user["id"], cfg) == 1

    def test_two_workers_cannot_both_take_the_last_check(self, client, db_session, application_factory, sample_job, user):
        import threading

        from app.core.database import SessionLocal

        first, second = self._applications(client, application_factory, sample_job["id"], 2)
        _add_runs(db_session, user["id"], 1)  # exactly one check left
        barrier = threading.Barrier(2)
        outcome: dict[int, str] = {}

        def worker(application_id):
            db = SessionLocal()
            try:
                app = db.get(Application, application_id)
                cfg = service.resolve_for_user(db, user["id"])
                barrier.wait()
                try:
                    service.reserve_cv_check(db, user["id"], cfg, app)
                    outcome[application_id] = "started"
                except service.AIMonthlyLimitError:
                    db.rollback()
                    outcome[application_id] = "refused"
            finally:
                db.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in (first, second)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert sorted(outcome.values()) == ["refused", "started"]
        db_session.expire_all()
        statuses = {db_session.get(Application, i).analysis_status for i in (first, second)}
        assert AnalysisStatus.ANALYZING in statuses

    def test_two_workers_cannot_both_take_the_last_job_analysis(self, db_session, user):
        import threading

        from app.core.database import SessionLocal

        _add_runs(db_session, user["id"], 1, kind="vacancy")  # exactly one left
        barrier = threading.Barrier(2)
        outcome: dict[int, str] = {}

        def worker(idx):
            db = SessionLocal()
            try:
                cfg = service.resolve_for_user(db, user["id"])
                barrier.wait()
                try:
                    service.reserve_job_analysis(db, user["id"], cfg)
                    outcome[idx] = "reserved"
                except service.AIMonthlyJobLimitError:
                    db.rollback()
                    outcome[idx] = "refused"
            finally:
                db.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert sorted(outcome.values()) == ["refused", "reserved"]

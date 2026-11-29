"""The language of the public application form.

HR chooses the form's language before the AI writes its questions:

* ``POST /jobs/analyze`` takes ``form_language`` and the prompt asks for the
  questions in it, with English keys;
* the language is stored with the form and handed to the public page;
* AI keys survive normalisation, so a form in Uzbek or Russian still has the
  ``full_name``/``email`` keys that candidate identity relies on.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from tests.payloads import JOB_PAYLOAD

from app.schemas.application_form import normalise_application_fields
from app.schemas.job import JobAIAnalysisResult
from app.services.ai.job_analyzer import FORM_LANGUAGE_NAMES, _build_prompt, _parse_job_response

UZ_FIELDS = [
    {"key": "full_name", "label": "Ism va familiya", "type": "text", "required": True},
    {"key": "email", "label": "Elektron pochta", "type": "email", "required": True},
    {"key": "resume", "label": "Rezyume", "type": "file", "required": False},
]


def _create_job(client, headers, fields=UZ_FIELDS, language="uz"):
    form = {"fields": fields}
    if language is not None:
        form["language"] = language
    response = client.post(
        "/api/jobs", json=dict(JOB_PAYLOAD, application_form=form), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestPrompt:
    @pytest.mark.parametrize("code", ["uz", "kiril", "ru", "en"])
    def test_prompt_asks_for_the_chosen_language(self, code):
        prompt = _build_prompt("Acme hires a marketer", code)
        assert f"option in {FORM_LANGUAGE_NAMES[code]}" in prompt
        assert "Keys stay in English" in prompt

    def test_uzbek_names_its_script(self):
        assert "Latin" in FORM_LANGUAGE_NAMES["uz"]
        assert "Cyrillic" in FORM_LANGUAGE_NAMES["kiril"]

    def test_without_a_language_the_questions_follow_the_vacancy(self):
        prompt = _build_prompt("Acme hires a marketer")
        assert "option in the language the vacancy is written in" in prompt
        assert "whatever language the vacancy itself" not in prompt
        # "English" is in the prompt anyway (the keys); the others must not be.
        for code in ("uz", "kiril", "ru"):
            assert FORM_LANGUAGE_NAMES[code] not in prompt

    def test_prompt_asks_for_the_identity_keys(self):
        prompt = _build_prompt("Acme hires a marketer", "ru")
        for key in ('"full_name"', '"email"', '"resume"'):
            assert key in prompt

    def test_vacancy_text_with_braces_is_kept_as_is(self):
        prompt = _build_prompt("Budget: {salary} {0}", "en")
        assert "Budget: {salary} {0}" in prompt


class TestAnalyzeEndpoint:
    def _analyze(self, client, headers, body):
        with patch("app.routers.jobs.analyze_vacancy", new_callable=AsyncMock) as analyze:
            analyze.return_value = JobAIAnalysisResult(company_name="Acme", position="Dev")
            response = client.post("/api/jobs/analyze", json=body, headers=headers)
        return response, analyze

    def test_form_language_reaches_the_analyzer(self, client, user):
        response, analyze = self._analyze(
            client, user["headers"], {"content": "Acme hires", "form_language": "kiril"}
        )
        assert response.status_code == 200, response.text
        assert analyze.await_args.kwargs["form_language"] == "kiril"

    def test_form_language_is_optional(self, client, user):
        response, analyze = self._analyze(client, user["headers"], {"content": "Acme hires"})
        assert response.status_code == 200, response.text
        assert analyze.await_args.kwargs["form_language"] is None

    def test_unknown_form_language_rejected(self, client, user):
        response, analyze = self._analyze(
            client, user["headers"], {"content": "Acme hires", "form_language": "de"}
        )
        assert response.status_code == 422
        analyze.assert_not_awaited()


class TestAIKeys:
    def test_ai_key_is_kept_next_to_a_translated_label(self):
        fields = normalise_application_fields(UZ_FIELDS)
        assert [f["key"] for f in fields] == ["full_name", "email", "resume"]
        assert fields[0]["label"] == "Ism va familiya"

    def test_ai_key_is_cleaned(self):
        (field,) = normalise_application_fields(
            [{"key": "Full Name!", "label": "Имя и фамилия", "type": "text"}]
        )
        assert field["key"] == "full_name"

    def test_unusable_ai_key_falls_back_to_the_label(self):
        (field,) = normalise_application_fields(
            [{"key": "Имя", "label": "Portfolio link", "type": "url"}]
        )
        assert field["key"] == "portfolio_link"

    def test_duplicate_ai_keys_are_made_unique(self):
        fields = normalise_application_fields(
            [
                {"key": "phone", "label": "Telefon", "type": "phone"},
                {"key": "phone", "label": "Qo'shimcha telefon", "type": "phone"},
            ]
        )
        assert [f["key"] for f in fields] == ["phone", "phone_2"]

    def test_parsed_ai_answer_keeps_the_keys(self):
        raw = {
            "company_name": "Acme",
            "position": "Marketolog",
            "application_fields": [
                {"key": "full_name", "label": "Полное имя", "type": "text", "required": True},
                {"key": "email", "label": "Электронная почта", "type": "email"},
            ],
        }
        result = _parse_job_response(json.dumps(raw, ensure_ascii=False))
        assert [f["key"] for f in result.application_fields] == ["full_name", "email"]


class TestStoredLanguage:
    def test_language_is_stored_and_returned(self, client, user):
        job = _create_job(client, user["headers"], language="ru")
        assert job["application_form"]["language"] == "ru"
        form = client.get(
            f"/api/jobs/{job['id']}/application-form", headers=user["headers"]
        ).json()
        assert form["language"] == "ru"

    def test_public_page_gets_the_language(self, client, user):
        job = _create_job(client, user["headers"], language="kiril")
        token = job["application_form"]["public_token"]
        body = client.get(f"/api/public/applications/{token}").json()
        assert body["language"] == "kiril"

    def test_form_without_language_has_none(self, client, user):
        job = _create_job(client, user["headers"], language=None)
        assert job["application_form"]["language"] is None
        token = job["application_form"]["public_token"]
        assert client.get(f"/api/public/applications/{token}").json()["language"] is None

    def test_unknown_language_rejected(self, client, user):
        payload = dict(JOB_PAYLOAD, application_form={"fields": UZ_FIELDS, "language": "fr"})
        response = client.post("/api/jobs", json=payload, headers=user["headers"])
        assert response.status_code == 422

    def test_update_without_language_keeps_it(self, client, user):
        job = _create_job(client, user["headers"], language="uz")
        fields = job["application_form"]["fields"]
        response = client.put(
            f"/api/jobs/{job['id']}/application-form",
            json={"fields": fields},
            headers=user["headers"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["language"] == "uz"

    def test_update_with_language_changes_it(self, client, user):
        job = _create_job(client, user["headers"], language="uz")
        fields = job["application_form"]["fields"]
        response = client.put(
            f"/api/jobs/{job['id']}/application-form",
            json={"fields": fields, "language": "en"},
            headers=user["headers"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["language"] == "en"

    def test_put_creates_a_form_with_its_language(self, client, user):
        job = client.post("/api/jobs", json=JOB_PAYLOAD, headers=user["headers"]).json()
        response = client.put(
            f"/api/jobs/{job['id']}/application-form",
            json={"fields": UZ_FIELDS, "language": "uz"},
            headers=user["headers"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["language"] == "uz"


class TestCandidateIdentityInAnotherLanguage:
    def _submit(self, client, token, values):
        return client.post(
            f"/api/public/applications/{token}/submit",
            files={"values": (None, json.dumps(values))},
        )

    def test_uzbek_form_keeps_the_candidate_name_and_email(self, client, user):
        job = _create_job(client, user["headers"], language="uz")
        token = job["application_form"]["public_token"]
        name_id, email_id, _resume_id = [f["id"] for f in job["application_form"]["fields"]]

        response = self._submit(client, token, {name_id: "Ali Valiyev", email_id: "ali@example.com"})
        assert response.status_code == 201, response.text

        (application,) = client.get(
            f"/api/applications?job_id={job['id']}", headers=user["headers"]
        ).json()
        assert application["name"] == "Ali Valiyev"
        assert application["email"] == "ali@example.com"

    def test_email_question_found_by_type_when_its_key_is_not_email(self, client, user):
        # A question HR added by hand in Russian: its key comes from the label.
        fields = [{"label": "Электронная почта", "type": "email", "required": True}]
        job = _create_job(client, user["headers"], fields=fields, language="ru")
        token = job["application_form"]["public_token"]
        (field,) = job["application_form"]["fields"]
        assert field["key"] != "email"

        response = self._submit(client, token, {field["id"]: "olga@example.com"})
        assert response.status_code == 201, response.text

        (application,) = client.get(
            f"/api/applications?job_id={job['id']}", headers=user["headers"]
        ).json()
        assert application["email"] == "olga@example.com"

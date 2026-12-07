"""The language of the public application form.

HR chooses the form's language before the AI writes its questions:

* ``POST /jobs/analyze`` takes ``form_language`` and the prompt asks for the
  job details and the questions in it, with English keys;
* an answer that comes back in another alphabet is translated with one more
  call, keeping keys, types and the draft itself when that call fails;
* the language is stored with the form and handed to the public page;
* AI keys survive normalisation, so a form in Uzbek or Russian still has the
  ``full_name``/``email`` keys that candidate identity relies on.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.payloads import JOB_PAYLOAD

from app.schemas.application_form import normalise_application_fields
from app.schemas.job import JobAIAnalysisResult
from app.services.ai.job_analyzer import (
    FORM_LANGUAGE_NAMES,
    _build_prompt,
    _parse_job_response,
    analyze_vacancy,
    is_in_other_language,
    needs_translation,
)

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

    def test_job_details_are_written_in_the_form_language_too(self):
        # Candidates see the position and description next to the questions.
        prompt = _build_prompt("Acme marketolog izlaydi", "ru")
        assert "Write position, description, required_skills, required_experience" in prompt
        assert "translate them" in prompt
        assert "Do not translate" not in prompt

    def test_language_is_repeated_after_the_vacancy(self):
        prompt = _build_prompt("Acme marketolog izlaydi", "ru")
        reminder = f"Write the JSON values in {FORM_LANGUAGE_NAMES['ru']}"
        assert prompt.index(reminder) > prompt.index("Acme marketolog izlaydi")

    def test_no_reminder_without_a_language(self):
        assert "Write the JSON values in" not in _build_prompt("Acme hires a marketer")


# Texts in each language, long enough to judge (100+ Cyrillic letters).
UZ_TEXT = (
    "Ferzo qurilish materiallari marketpleysi. Marketolog vazifalari: auditoriya "
    "segmentlari va takliflar ishlab chiqish, Google Ads kampaniyalarini yuritish, "
    "haftalik hisobot tayyorlash."
)
RU_TEXT = (
    "Ferzo — маркетплейс строительных материалов. Обязанности маркетолога: "
    "сегменты аудитории и предложения, ведение кампаний Google Ads, Yandex Direct "
    "и Telegram Ads, еженедельные отчёты по GA4."
)
KIRIL_TEXT = (
    "Ферзо қурилиш материаллари маркетплейси. Маркетолог вазифалари: аудитория "
    "сегментлари ва таклифлар ишлаб чиқиш, Google Ads кампанияларини юритиш, "
    "ҳафталик ҳисобот тайёрлаш."
)
EN_TEXT = (
    "Ferzo is a marketplace for building materials. The marketer plans audience "
    "segments and offers, runs Google Ads campaigns and writes weekly reports."
)


class TestLanguageCheck:
    @pytest.mark.parametrize(
        ("text", "form_language", "expected"),
        [
            (UZ_TEXT, "uz", False),
            (UZ_TEXT, "ru", True),
            (UZ_TEXT, "kiril", True),
            (RU_TEXT, "ru", False),
            (RU_TEXT, "uz", True),
            (RU_TEXT, "en", True),
            (RU_TEXT, "kiril", True),
            (KIRIL_TEXT, "kiril", False),
            (KIRIL_TEXT, "ru", True),
            (KIRIL_TEXT, "uz", True),
            (EN_TEXT, "en", False),
            # Same alphabet: Uzbek (Latin) and English are not told apart.
            (EN_TEXT, "uz", False),
            (UZ_TEXT, "en", False),
        ],
    )
    def test_alphabet_decides(self, text, form_language, expected):
        assert is_in_other_language(text, form_language) is expected

    def test_short_texts_are_not_judged(self):
        assert is_in_other_language("Telefon raqami", "ru") is False

    def test_an_uzbek_place_name_keeps_a_russian_text_russian(self):
        assert is_in_other_language(RU_TEXT + " Офис в Ўзбекистон.", "ru") is False

    def test_untranslated_questions_are_caught_next_to_a_translated_description(self):
        result = JobAIAnalysisResult(
            position="Маркетолог",
            description=RU_TEXT,
            application_fields=normalise_application_fields(
                [
                    {"key": "full_name", "label": "Ism va familiyangiz", "type": "text"},
                    {"key": "experience", "label": "Necha yillik tajribangiz bor?", "type": "number"},
                ]
            ),
        )
        assert needs_translation(result, "ru") is True

    def test_answer_in_the_form_language_needs_nothing(self):
        result = JobAIAnalysisResult(
            position="Маркетолог",
            description=RU_TEXT,
            application_fields=normalise_application_fields(RU_FIELDS),
        )
        assert needs_translation(result, "ru") is False
        assert needs_translation(result, None) is False


RU_FIELDS = [
    {"key": "full_name", "label": "Имя и фамилия", "type": "text", "required": True},
    {"key": "email", "label": "Электронная почта", "type": "email", "required": True},
    {
        "key": "channel",
        "label": "Какой рекламный канал вы знаете лучше всего?",
        "type": "select",
        "options": ["Google Ads", "Яндекс Директ", "Таргетированная реклама"],
    },
]

UZ_ANSWER = {
    "company_name": "FERZO.UZ",
    "position": "Marketolog va SMM mutaxassisi",
    "description": UZ_TEXT,
    "required_skills": "Google Ads, SEO, Kontent yaratish",
    "required_experience": "Kamida 2 yil tajriba",
    "application_fields": [
        {"key": "full_name", "label": "Ism va familiya", "type": "text", "required": True},
        {"key": "email", "label": "Elektron pochta", "type": "email", "required": True},
        {
            "key": "channel",
            "label": "Qaysi reklama kanalini yaxshi bilasiz?",
            "type": "select",
            "options": ["Google Ads", "Yandex Direkt", "Target reklama"],
        },
    ],
}

RU_TRANSLATION = {
    "position": "Маркетолог и SMM-специалист",
    "description": RU_TEXT,
    "required_skills": "Google Ads, SEO, Создание контента",
    "required_experience": "Опыт не менее 2 лет",
    "application_fields": [
        {"label": field["label"], "description": "", "options": field.get("options", [])}
        for field in RU_FIELDS
    ],
}

AI_CFG = {
    "provider": "openrouter",
    "model": "test/model",
    "api_key": "sk-or-v1-test",
    "base_url": "https://openrouter.ai/api/v1",
    "max_retries": 0,
    "retry_base_delay": 0,
    "max_retry_wait": 0,
    "retry_budget": 0,
    "request_timeout": 5,
    "http_referer": "http://localhost:8000",
    "app_title": "YolLab",
    "max_content_length": 50000,
}


def _reply(content, status_code=200):
    """A provider reply in the OpenAI chat shape."""
    response = MagicMock()
    response.status_code = status_code
    response.headers = {}
    if status_code == 200:
        body = {"choices": [{"message": {"content": json.dumps(content)}, "finish_reason": "stop"}]}
    else:
        body = {"error": {"message": "bad request"}}
    response.json.return_value = body
    response.text = json.dumps(body)
    return response


def _analyze(*replies, form_language="ru"):
    client = MagicMock()
    client.post = AsyncMock(side_effect=list(replies))
    with patch("app.services.ai.job_analyzer._get_client", return_value=client):
        result = asyncio.run(
            analyze_vacancy("FERZO.UZ marketolog izlaydi", cfg=AI_CFG, form_language=form_language)
        )
    return result, client


def _sent_prompt(client, call_index):
    return client.post.await_args_list[call_index].kwargs["json"]["messages"][1]["content"]


class TestTranslatingAWrongLanguageAnswer:
    def test_answer_in_another_language_is_translated(self):
        result, client = _analyze(_reply(UZ_ANSWER), _reply(RU_TRANSLATION))

        assert client.post.await_count == 2
        prompt = _sent_prompt(client, 1)
        assert f"into {FORM_LANGUAGE_NAMES['ru']}" in prompt
        assert "Qaysi reklama kanalini yaxshi bilasiz?" in prompt

        assert result.company_name == "FERZO.UZ"  # names stay as written
        assert result.position == "Маркетолог и SMM-специалист"
        assert result.description == RU_TEXT
        assert result.required_experience == "Опыт не менее 2 лет"
        fields = result.application_fields
        assert [f["key"] for f in fields] == [
            "full_name", "email", "channel", "github_url", "linkedin_url"
        ]
        assert [f["type"] for f in fields] == ["text", "email", "select", "url", "url"]
        assert [f["label"] for f in fields[:3]] == [f["label"] for f in RU_FIELDS]
        assert fields[2]["options"] == RU_FIELDS[2]["options"]
        assert fields[0]["required"] is True
        # The profile questions are ours, in the form language, and were never
        # part of the translation request.
        assert [f["label"] for f in fields[3:]] == ["Профиль GitHub", "Профиль LinkedIn"]
        assert "GitHub" not in _sent_prompt(client, 1)

    def test_answer_already_in_the_form_language_costs_one_call(self):
        ru_answer = dict(RU_TRANSLATION, company_name="FERZO.UZ", application_fields=RU_FIELDS)
        result, client = _analyze(_reply(ru_answer))

        assert client.post.await_count == 1
        assert result.position == "Маркетолог и SMM-специалист"

    def test_failed_translation_keeps_the_draft(self):
        result, client = _analyze(_reply(UZ_ANSWER), _reply(None, status_code=400))

        assert client.post.await_count == 2
        assert result.position == "Marketolog va SMM mutaxassisi"
        assert result.application_fields[0]["label"] == "Ism va familiya"

    def test_reshaped_translation_keeps_the_original_questions(self):
        reshaped = dict(RU_TRANSLATION, application_fields=RU_TRANSLATION["application_fields"][:2])
        result, _ = _analyze(_reply(UZ_ANSWER), _reply(reshaped))

        assert result.position == "Маркетолог и SMM-специалист"
        assert [f["label"] for f in result.application_fields[:3]] == [
            f["label"] for f in UZ_ANSWER["application_fields"]
        ]

    def test_translation_cannot_add_text_the_vacancy_did_not_have(self):
        answer = dict(UZ_ANSWER, required_experience="")
        translation = dict(RU_TRANSLATION, required_experience="Опыт от 5 лет")
        result, _ = _analyze(_reply(answer), _reply(translation))

        assert result.required_experience == ""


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

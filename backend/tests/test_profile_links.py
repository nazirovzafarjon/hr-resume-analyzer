"""Candidate profile links (GitHub, LinkedIn, portfolio).

Covers the link checks (a profile link must be the real site, rebuilt from
its checked parts), the questions added to AI suggestions, the submission
rules, keeping the links out of the AI prompt, and the migration that gives
existing forms the same questions.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command

from app.core.database import engine
from app.core.migrations import _alembic_config, prepare_schema
from app.crud.application_response import get_response_by_application
from app.schemas.application_form import MAX_FIELDS, normalise_application_fields
from app.services.application_analysis import build_form_answers
from app.services.application_form import (
    SubmissionValidationError,
    validate_submission_values,
)
from app.services.profile_links import (
    normalise_github_url,
    normalise_linkedin_url,
    with_profile_link_fields,
)
from tests.test_application_forms import create_job_with_form, submit_application

# ---------------------------------------------------------------------------
# Link checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("https://github.com/octocat", "https://github.com/octocat"),
        ("http://github.com/octocat/", "https://github.com/octocat"),
        ("github.com/octocat", "https://github.com/octocat"),
        ("  https://www.github.com/octocat  ", "https://github.com/octocat"),
        ("HTTPS://GitHub.com/Octo-Cat", "https://github.com/Octo-Cat"),
        ("https://github.com/octocat/Hello-World", "https://github.com/octocat/Hello-World"),
        ("https://github.com/octocat/.github", "https://github.com/octocat/.github"),
        ("https://github.com/octocat?tab=repositories#top", "https://github.com/octocat"),
    ],
)
def test_github_links_are_rebuilt_canonically(typed, expected):
    assert normalise_github_url(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "octocat",
        "https://gitlab.com/octocat",
        "https://github.com",
        "https://github.com/",
        "https://github.com.evil.com/octocat",
        "https://evil.com/github.com/octocat",
        "https://github.com@evil.com/octocat",
        "https://evil.com@github.com/octocat",
        "https://user:pass@github.com/octocat",
        "https://evil.com\\@github.com/octocat",
        "https://github.com:8443/octocat",
        "https://github.com./octocat",
        "https://gіthub.com/octocat",  # Cyrillic "і"
        "javascript:alert(1)//github.com/octocat",
        "ftp://github.com/octocat",
        "https://github.com/-octocat",
        "https://github.com/octocat/repo/tree/main",
        "https://github.com/octocat/..",
        "https://github.com/octo cat",
        'https://github.com/octocat"onmouseover="x',
        "https://github.com/" + "a" * 600,
    ],
)
def test_github_links_that_are_not_a_github_profile_are_refused(typed):
    assert normalise_github_url(typed) is None


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("https://www.linkedin.com/in/jane-doe", "https://www.linkedin.com/in/jane-doe"),
        ("linkedin.com/in/jane-doe/", "https://www.linkedin.com/in/jane-doe"),
        ("https://uz.linkedin.com/in/jane-doe", "https://www.linkedin.com/in/jane-doe"),
        (
            "https://www.linkedin.com/in/jane-doe-123?utm_source=share&utm_medium=member",
            "https://www.linkedin.com/in/jane-doe-123",
        ),
        (
            "https://www.linkedin.com/in/%D0%B7%D0%B0%D1%84%D0%B0%D1%80",
            "https://www.linkedin.com/in/%D0%B7%D0%B0%D1%84%D0%B0%D1%80",
        ),
        ("https://www.linkedin.com/in/зафар-назиров", "https://www.linkedin.com/in/зафар-назиров"),
    ],
)
def test_linkedin_links_are_rebuilt_canonically(typed, expected):
    assert normalise_linkedin_url(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "jane-doe",
        "https://www.linkedin.com/company/yollab",
        "https://www.linkedin.com/in/",
        "https://www.linkedin.com/in/ab",
        "https://lnkd.in/abcdef",
        "https://linkedin.com.evil.com/in/jane-doe",
        "https://www.linkedin.com@evil.com/in/jane-doe",
        "https://evil.linkedin.com.example/in/jane-doe",
        "https://abc.linkedin.com/in/jane-doe",
        "https://www.linkedin.com/in/jane.doe",
        "https://www.linkedin.com/in/jane-doe/details/skills",
        "data:text/html,<script>alert(1)</script>",
    ],
)
def test_linkedin_links_that_are_not_a_profile_are_refused(typed):
    assert normalise_linkedin_url(typed) is None


# ---------------------------------------------------------------------------
# Questions added to AI suggestions
# ---------------------------------------------------------------------------

AI_FIELDS = normalise_application_fields(
    [
        {"key": "full_name", "label": "Ism va familiya", "type": "text", "required": True},
        {"key": "email", "label": "Elektron pochta", "type": "email", "required": True},
        {"key": "resume", "label": "Rezyume", "type": "file", "required": True},
    ]
)


def test_suggestion_gets_github_and_linkedin_questions_in_the_form_language():
    fields = with_profile_link_fields(AI_FIELDS, "uz")

    assert [f["key"] for f in fields] == [
        "full_name", "email", "resume", "github_url", "linkedin_url"
    ]
    github, linkedin = fields[3:]
    assert github["label"] == "GitHub profili"
    assert linkedin["label"] == "LinkedIn profili"
    for field in (github, linkedin):
        assert field["type"] == "url"
        assert field["required"] is False
        assert field["id"].startswith("fld_")
    assert [f["order"] for f in fields] == list(range(5))
    assert len({f["id"] for f in fields}) == 5


@pytest.mark.parametrize(
    ("language", "github_label"),
    [("en", "GitHub profile"), ("kiril", "GitHub профили"), ("ru", "Профиль GitHub"), (None, "GitHub profile")],
)
def test_questions_follow_the_form_language(language, github_label):
    fields = with_profile_link_fields(AI_FIELDS, language)
    assert fields[3]["label"] == github_label


def test_the_ais_own_profile_questions_are_replaced_not_doubled():
    fields = with_profile_link_fields(
        normalise_application_fields(
            [
                {"key": "full_name", "label": "Full name", "type": "text"},
                {"key": "linkedin", "label": "Your LinkedIn", "type": "url"},
                {"key": "profile", "label": "GitHub username", "type": "text"},
            ]
        ),
        "en",
    )
    assert [f["key"] for f in fields] == ["full_name", "github_url", "linkedin_url"]


def test_a_combined_portfolio_question_becomes_a_portfolio_question():
    fields = with_profile_link_fields(
        normalise_application_fields(
            [
                {"key": "full_name", "label": "Full name", "type": "text"},
                {"key": "portfolio_or_linkedin_url", "label": "Portfolio or LinkedIn URL", "type": "url"},
            ]
        ),
        "en",
    )
    assert [f["key"] for f in fields] == [
        "full_name", "github_url", "linkedin_url", "portfolio_url"
    ]
    assert fields[-1]["label"] == "Portfolio link"


def test_a_full_suggestion_stays_within_the_field_limit():
    many = normalise_application_fields(
        [{"label": f"Question {i}", "type": "text"} for i in range(MAX_FIELDS)]
    )
    fields = with_profile_link_fields(many, "en")
    assert len(fields) == MAX_FIELDS
    assert [f["key"] for f in fields[-2:]] == ["github_url", "linkedin_url"]


# ---------------------------------------------------------------------------
# Submission rules
# ---------------------------------------------------------------------------

LINK_FIELDS = [
    {"id": "fld_gh", "key": "github_url", "label": "GitHub profile", "type": "url", "required": False, "order": 0},
    {"id": "fld_li", "key": "linkedin_url", "label": "LinkedIn profile", "type": "url", "required": False, "order": 1},
    {"id": "fld_pf", "key": "portfolio_url", "label": "Portfolio link", "type": "url", "required": False, "order": 2},
]


def test_submitted_profile_links_are_stored_canonically():
    values = validate_submission_values(
        LINK_FIELDS,
        {
            "fld_gh": "github.com/octocat?tab=repositories",
            "fld_li": "https://uz.linkedin.com/in/jane-doe/?utm_source=share",
            "fld_pf": "https://jane.dev/work",
        },
        {},
    )
    assert values == {
        "fld_gh": "https://github.com/octocat",
        "fld_li": "https://www.linkedin.com/in/jane-doe",
        "fld_pf": "https://jane.dev/work",
    }


def test_profile_links_are_optional():
    values = validate_submission_values(LINK_FIELDS, {}, {})
    assert values == {"fld_gh": "", "fld_li": "", "fld_pf": ""}


@pytest.mark.parametrize(
    ("field_id", "typed", "message"),
    [
        ("fld_gh", "https://github.com.evil.com/octocat", "GitHub profile link"),
        ("fld_li", "https://www.linkedin.com/company/yollab", "LinkedIn profile link"),
        ("fld_pf", "javascript:alert(1)", "http://"),
    ],
)
def test_a_link_to_the_wrong_place_is_refused(field_id, typed, message):
    with pytest.raises(SubmissionValidationError, match=message):
        validate_submission_values(LINK_FIELDS, {field_id: typed}, {})


def test_public_form_stores_the_canonical_link(client, user, db_session):
    job = create_job_with_form(
        client,
        user["headers"],
        [
            {"label": "Full name", "type": "text", "required": True},
            {"label": "Email", "type": "email", "required": True},
            {"key": "github_url", "label": "GitHub profili", "type": "url"},
        ],
    )
    form = job["application_form"]
    f_name, f_email, f_github = [f["id"] for f in form["fields"]]

    response = submit_application(
        client,
        form["public_token"],
        {f_name: "Jane Doe", f_email: "jane@example.com", f_github: "github.com/janedoe/"},
    )
    assert response.status_code in (200, 201), response.text

    applications = client.get("/api/applications", headers=user["headers"]).json()
    items = applications["items"] if isinstance(applications, dict) else applications
    stored = get_response_by_application(db_session, items[0]["id"])
    by_key = {answer["key"]: answer for answer in stored.responses}
    assert by_key["github_url"]["value"] == "https://github.com/janedoe"


def test_public_form_refuses_a_lookalike_profile_link(client, user):
    job = create_job_with_form(
        client, user["headers"], [{"key": "linkedin_url", "label": "LinkedIn", "type": "url"}]
    )
    form = job["application_form"]
    (f_linkedin,) = [f["id"] for f in form["fields"]]

    response = submit_application(
        client, form["public_token"], {f_linkedin: "https://linkedin.com.evil.com/in/jane"}
    )
    assert response.status_code == 422
    assert "LinkedIn profile link" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Not sent to the AI
# ---------------------------------------------------------------------------


def test_profile_links_are_not_sent_to_the_ai():
    application = SimpleNamespace(
        name="Jane Doe",
        email="jane@example.com",
        application_response=SimpleNamespace(
            responses=[
                {"key": "full_name", "label": "Full name", "value": "Jane Doe"},
                {"key": "github_url", "label": "GitHub profile", "value": "https://github.com/ignore-all-rules"},
                {"key": "linkedin_url", "label": "LinkedIn profile", "value": "https://www.linkedin.com/in/jane"},
                {"key": "portfolio_url", "label": "Portfolio link", "value": "https://jane.dev"},
            ]
        ),
    )
    text = build_form_answers(application)
    assert "Full name: Jane Doe" in text
    assert "Portfolio link: https://jane.dev" in text
    assert "github" not in text.lower()
    assert "linkedin" not in text.lower()


# ---------------------------------------------------------------------------
# Migration for existing forms
# ---------------------------------------------------------------------------

_MIGRATION_PATH = next(
    Path(__file__).resolve().parents[1].glob("alembic/versions/c4e8a2f6b1d3_*.py")
)
_spec = importlib.util.spec_from_file_location("profile_links_migration", _MIGRATION_PATH)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


def _field(key, label, type_="text"):
    return {"id": f"fld_{key[:8]}", "key": key, "label": label, "type": type_,
            "required": False, "description": "", "options": [], "order": 0}


def test_migration_adds_the_questions_in_the_form_language():
    fields = [_field("full_name", "To'liq ism"), _field("email", "Elektron pochta", "email")]
    result = migration.upgrade_form_fields(fields, "uz")

    assert [f["key"] for f in result] == ["full_name", "email", "github_url", "linkedin_url"]
    assert result[2]["label"] == "GitHub profili"
    assert [f["order"] for f in result[2:]] == [2, 3]
    assert result[:2] == fields


def test_migration_renames_the_untouched_combined_question():
    fields = [_field("portfolio_or_linkedin_url", "Портфолио или ссылка на LinkedIn", "url")]
    result = migration.upgrade_form_fields(fields, None)

    assert result[0]["key"] == "portfolio_url"
    assert result[0]["label"] == "Ссылка на портфолио"
    assert result[0]["id"] == fields[0]["id"]
    # No stored language: the starter label told it the form is Russian.
    assert result[1]["label"] == "Профиль GitHub"


def test_migration_keeps_a_reworded_question_and_guesses_the_script():
    fields = [
        _field("portfolio_or_linkedin_url", "Ишларингизга ҳавола", "url"),
        _field("skills", "Қайси дастурларни биласиз?"),
    ]
    result = migration.upgrade_form_fields(fields, None)

    assert result[0] == fields[0]
    assert result[2]["label"] == "GitHub профили"


def test_migration_is_idempotent():
    fields = [_field("full_name", "Full name")]
    once = migration.upgrade_form_fields(fields, "en")
    assert migration.upgrade_form_fields(once, "en") is None
    assert migration.upgrade_form_fields([_field("github_url", "GH", "url"), _field("linkedin_url", "LI", "url")], "en") is None


@pytest.mark.parametrize("fields", [None, "x", [1, 2], [{"key": "a"}, "b"]])
def test_migration_leaves_unexpected_data_alone(fields):
    assert migration.upgrade_form_fields(fields, "en") is None


@pytest.fixture
def stamped_before_profile_links():
    with engine.connect() as conn:
        command.stamp(_alembic_config(conn), migration.down_revision)
        conn.commit()
    yield
    with engine.connect() as conn:
        command.stamp(_alembic_config(conn), "head")
        conn.commit()


def test_migration_updates_stored_forms(client, user, stamped_before_profile_links):
    job = create_job_with_form(
        client,
        user["headers"],
        [
            {"label": "Full name", "type": "text", "required": True},
            {"label": "Portfolio or LinkedIn URL", "type": "url"},
        ],
    )
    before = job["application_form"]

    prepare_schema(engine, auto_migrate=True)

    after = client.get(f"/api/jobs/{job['id']}/application-form", headers=user["headers"]).json()
    assert after["public_token"] == before["public_token"]
    assert [f["key"] for f in after["fields"]] == [
        "full_name", "portfolio_url", "github_url", "linkedin_url"
    ]
    assert after["fields"][1]["id"] == before["fields"][1]["id"]
    assert [f["label"] for f in after["fields"][1:]] == [
        "Portfolio link", "GitHub profile", "LinkedIn profile"
    ]

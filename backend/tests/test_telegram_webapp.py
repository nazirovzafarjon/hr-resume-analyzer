"""Telegram Mini App: signed launch data, the session exchange and its buttons."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import MenuButtonDefault, MenuButtonWebApp

from app.bot import __main__ as bot_main
from app.bot import actions
from app.core.config import settings
from app.core.security import create_candidate_email_verification_token
from app.models.audit_log import AuditLog
from app.models.telegram_link import TelegramAccountKind, TelegramLink
from app.models.user import User
from app.services.telegram import notifier, webapp
from app.services.telegram.linking import TelegramProfile
from app.services.telegram.webapp import InitDataError, sign_init_data, verify_init_data

BOT_TOKEN = "123:test-token"
TG_USER = 555_000_222
SITE = "https://hr.example.com"
URL = "/api/telegram/webapp/session"


@pytest.fixture
def webapp_on(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_ENABLED", True)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_USERNAME", "ra_test_bot")
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", SITE)


def _fields(user_id=TG_USER, auth_date=None, **extra):
    when = auth_date if auth_date is not None else int(datetime.now(timezone.utc).timestamp())
    user = {"id": user_id, "first_name": "Jane", "language_code": "uz"}
    return {"auth_date": str(when), "query_id": "AAH", "user": json.dumps(user), **extra}


def _init_data(token=BOT_TOKEN, **kwargs):
    return sign_init_data(_fields(**kwargs), token)


def _verify(init_data, max_age=3600, now=None):
    return verify_init_data(init_data, bot_token=BOT_TOKEN, max_age_seconds=max_age, now=now)


def _link(db, kind, owner_id, telegram_user_id=TG_USER):
    owner = {"user_id": owner_id} if kind == TelegramAccountKind.HR else {"candidate_account_id": owner_id}
    db.add(TelegramLink(kind=kind, telegram_user_id=telegram_user_id, chat_id=telegram_user_id, **owner))
    db.commit()


@pytest.fixture
def candidate(client):
    response = client.post(
        "/api/candidate/auth/register",
        json={"email": "jane@example.com", "full_name": "Jane", "password": "CandidatePass1"},
    )
    assert response.status_code == 201, response.text
    candidate_id = response.json()["candidate"]["id"]
    client.post(
        "/api/candidate/auth/verify-email",
        json={
            "token": create_candidate_email_verification_token(candidate_id),
            "registration_key": response.json()["registration_key"],
        },
    )
    return {"id": candidate_id}


def _bearer(body):
    return {"Authorization": f"Bearer {body['access_token']}"}


# --- Signature and age --------------------------------------------------------------


def test_valid_init_data_names_the_telegram_user():
    user = _verify(_init_data())
    assert user.telegram_user_id == TG_USER and user.language_code == "uz"


def test_signature_field_is_part_of_the_signed_data():
    signed = _init_data(signature="ed25519-proof")
    assert _verify(signed).telegram_user_id == TG_USER
    # Dropping a signed field breaks the hash, whichever field it is.
    without = "&".join(part for part in signed.split("&") if not part.startswith("signature="))
    with pytest.raises(InitDataError):
        _verify(without)


@pytest.mark.parametrize(
    "init_data",
    [
        "",
        "x" * 5000,
        "not a query string",
        sign_init_data(_fields(), "999:another-bot"),
        _init_data().replace("hash=", "hash=0"),
        "&".join(part for part in _init_data().split("&") if not part.startswith("hash=")),
        _init_data() + "&auth_date=1",
    ],
    ids=["empty", "too-long", "malformed", "other-bot", "bad-hash", "no-hash", "repeated-field"],
)
def test_forged_or_broken_init_data_is_refused(init_data):
    with pytest.raises(InitDataError):
        _verify(init_data)


def test_tampered_user_is_refused():
    signed = _init_data()
    forged = signed.replace(str(TG_USER), str(TG_USER + 1))
    assert forged != signed
    with pytest.raises(InitDataError):
        _verify(forged)


def test_age_limits():
    now = datetime.now(timezone.utc)
    stamp = int(now.timestamp())
    assert _verify(_init_data(auth_date=stamp - 3500), now=now)
    with pytest.raises(InitDataError):
        _verify(_init_data(auth_date=stamp - 3700), now=now)
    # A little clock skew is fine, data "from the future" is not.
    assert _verify(_init_data(auth_date=stamp + 30), now=now)
    with pytest.raises(InitDataError):
        _verify(_init_data(auth_date=stamp + 600), now=now)


@pytest.mark.parametrize("fields", [{"auth_date": "soon"}, {"user": "{}"}, {"user": "not json"}])
def test_init_data_without_usable_date_or_user_is_refused(fields):
    with pytest.raises(InitDataError):
        _verify(sign_init_data({**_fields(), **fields}, BOT_TOKEN))


# --- POST /api/telegram/webapp/session ---------------------------------------------------


def test_session_needs_the_mini_app_configured(client, monkeypatch, webapp_on):
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173")
    assert client.post(URL, json={"init_data": _init_data()}).status_code == 503
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", SITE)
    monkeypatch.setattr(settings, "TELEGRAM_WEBAPP_ENABLED", False)
    assert client.post(URL, json={"init_data": _init_data()}).status_code == 503


def test_hr_signs_in_with_a_linked_telegram_account(client, user, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])

    response = client.post(URL, json={"init_data": _init_data()})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "hr" and body["refresh_token"]
    me = client.get("/api/auth/me", headers=_bearer(body))
    assert me.status_code == 200 and me.json()["email"] == user["email"]
    logins = [row for row in db_session.query(AuditLog).all() if row.action == "LOGIN"]
    assert any((row.details or {}).get("method") == "telegram" for row in logins)


def test_superuser_starts_in_the_hr_workspace(client, user, webapp_on, db_session):
    db_session.get(User, user["id"]).is_superuser = True
    db_session.commit()
    _link(db_session, TelegramAccountKind.HR, user["id"])

    body = client.post(URL, json={"init_data": _init_data()}).json()

    assert client.get("/api/auth/me", headers=_bearer(body)).json()["active_role"] == "user"


def test_candidate_signs_in_with_a_linked_telegram_account(client, candidate, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.CANDIDATE, candidate["id"])

    response = client.post(URL, json={"init_data": _init_data()})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "candidate"
    profile = client.get("/api/candidate/profile", headers=_bearer(body))
    assert profile.status_code == 200 and profile.json()["id"] == candidate["id"]
    # A candidate token never opens the HR side.
    assert client.get("/api/auth/me", headers=_bearer(body)).status_code == 401


def test_kind_picks_the_account_when_both_are_linked(client, user, candidate, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])
    _link(db_session, TelegramAccountKind.CANDIDATE, candidate["id"])

    assert client.post(URL, json={"init_data": _init_data()}).json()["kind"] == "hr"
    chosen = client.post(URL, json={"init_data": _init_data(), "kind": "candidate"}).json()
    assert chosen["kind"] == "candidate"


def test_unlinked_telegram_user_gets_404(client, user, webapp_on, db_session):
    assert client.post(URL, json={"init_data": _init_data()}).status_code == 404
    _link(db_session, TelegramAccountKind.HR, user["id"])
    response = client.post(URL, json={"init_data": _init_data(), "kind": "candidate"})
    assert response.status_code == 404
    # Someone else's Telegram account does not reach this link either.
    assert client.post(URL, json={"init_data": _init_data(user_id=TG_USER + 7)}).status_code == 404


def test_deactivated_account_cannot_sign_in(client, user, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])
    db_session.get(User, user["id"]).is_active = False
    db_session.commit()
    assert client.post(URL, json={"init_data": _init_data()}).status_code == 404


def test_forged_or_expired_data_gets_401(client, user, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])
    forged = sign_init_data(_fields(), "999:another-bot")
    assert client.post(URL, json={"init_data": forged}).status_code == 401
    old = int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp())
    assert client.post(URL, json={"init_data": _init_data(auth_date=old)}).status_code == 401


def test_request_is_validated(client, webapp_on):
    assert client.post(URL, json={"init_data": ""}).status_code == 422
    assert client.post(URL, json={"init_data": _init_data(), "kind": "admin"}).status_code == 422


# --- Launch URL and buttons ---------------------------------------------------------------


def test_launch_url_needs_a_public_https_crm(monkeypatch, webapp_on):
    url = webapp.launch_url("hr", "/applications/5")
    parsed = urlparse(url)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == f"{SITE}/tg"
    assert parse_qs(parsed.query) == {"as": ["hr"], "next": ["/applications/5"]}
    assert webapp.launch_url() == f"{SITE}/tg"

    for base in ("http://hr.example.com", "https://localhost:8443"):
        monkeypatch.setattr(settings, "FRONTEND_BASE_URL", base)
        assert webapp.launch_url("hr") is None
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", SITE)
    monkeypatch.setattr(settings, "TELEGRAM_ENABLED", False)
    assert webapp.launch_url("hr") is None


def test_site_button_opens_the_mini_app_or_falls_back_to_the_website(monkeypatch, webapp_on):
    button = notifier.site_button("uz", "btn_open_crm", "/applications/5", "hr")
    assert set(button) == {"text", "web_app"}
    assert parse_qs(urlparse(button["web_app"]["url"]).query)["next"] == ["/applications/5"]

    monkeypatch.setattr(settings, "TELEGRAM_WEBAPP_ENABLED", False)
    assert notifier.site_button("uz", "btn_open_crm", "/applications/5", "hr") == {
        "text": "🌐 CRM'da ochish",
        "url": f"{SITE}/applications/5",
    }
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173")
    assert notifier.site_button("uz", "btn_open_crm", "/applications/5", "hr") is None


def test_notifications_open_the_mini_app(webapp_on):
    hr_rows = notifier.hr_application_buttons("uz", 9)
    candidate_rows = notifier.application_buttons("uz", 9)
    hr_query = parse_qs(urlparse(hr_rows[1][0]["web_app"]["url"]).query)
    candidate_query = parse_qs(urlparse(candidate_rows[1][0]["web_app"]["url"]).query)
    assert hr_query == {"as": ["hr"], "next": ["/applications/9"]}
    assert candidate_query == {"as": ["candidate"], "next": ["/candidate/applications/9"]}


def _profile():
    return TelegramProfile(
        telegram_user_id=TG_USER, chat_id=TG_USER, username="jane_tg", first_name="Jane", language_code="uz"
    )


def _web_apps(buttons):
    return [button for row in buttons for button in row if "web_app" in button]


def test_home_menu_offers_the_mini_app(client, user, candidate, webapp_on, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])
    _link(db_session, TelegramAccountKind.CANDIDATE, candidate["id"])

    hr = _web_apps(actions.home(_profile(), "hr").buttons)
    assert [button["text"] for button in hr] == ["📱 CRM'ni ochish"]
    assert parse_qs(urlparse(hr[0]["web_app"]["url"]).query) == {"as": ["hr"]}
    own = _web_apps(actions.home(_profile(), "candidate").buttons)
    assert [button["text"] for button in own] == ["📱 Kabinetni ochish"]
    # The role picker comes first; the app button belongs to a chosen menu.
    assert _web_apps(actions.home(_profile()).buttons) == []


def test_home_menu_without_a_public_crm_has_no_app_button(client, user, webapp_on, monkeypatch, db_session):
    _link(db_session, TelegramAccountKind.HR, user["id"])
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173")
    assert _web_apps(actions.home(_profile(), "hr").buttons) == []


# --- Chat menu button -------------------------------------------------------------------


def test_menu_button_points_at_the_mini_app(webapp_on):
    bot = AsyncMock()
    asyncio.run(bot_main.configure_menu_button(bot))
    button = bot.set_chat_menu_button.await_args.kwargs["menu_button"]
    assert isinstance(button, MenuButtonWebApp)
    assert button.text == "CRM" and button.web_app.url == f"{SITE}/tg"


def test_menu_button_goes_back_to_commands_without_the_mini_app(monkeypatch, webapp_on):
    monkeypatch.setattr(settings, "TELEGRAM_WEBAPP_ENABLED", False)
    bot = AsyncMock()
    asyncio.run(bot_main.configure_menu_button(bot))
    assert isinstance(bot.set_chat_menu_button.await_args.kwargs["menu_button"], MenuButtonDefault)


def test_menu_button_failure_does_not_stop_the_bot(webapp_on):
    bot = AsyncMock()
    bot.set_chat_menu_button.side_effect = TelegramNetworkError(method=AsyncMock(), message="offline")
    asyncio.run(bot_main.configure_menu_button(bot))

"""Telegram account linking: API endpoints, token rules and bot commands."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlparse

import pytest

from app.bot import actions, handlers
from app.core.config import settings
from app.core.security import create_candidate_email_verification_token
from app.models.audit_log import AuditLog
from app.models.telegram_link import TelegramAccountKind, TelegramLink, TelegramLinkToken
from app.models.user import User
from app.services.telegram import linking
from app.services.telegram.linking import TelegramProfile, hash_token

TG_USER = 555_000_111


@pytest.fixture
def telegram_on(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_ENABLED", True)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "123:test-token")
    monkeypatch.setattr(settings, "TELEGRAM_BOT_USERNAME", "ra_test_bot")


def _profile(telegram_user_id=TG_USER, language_code="uz"):
    return TelegramProfile(
        telegram_user_id=telegram_user_id,
        chat_id=telegram_user_id,
        username="jane_tg",
        first_name="Jane",
        language_code=language_code,
    )


def _token_from(deep_link: str) -> str:
    parsed = urlparse(deep_link)
    assert parsed.netloc == "t.me" and parsed.path == "/ra_test_bot"
    return parse_qs(parsed.query)["start"][0]


def _issue(client, headers, kind="hr") -> str:
    response = client.post(f"/api/telegram/{kind}/link-token", headers=headers)
    assert response.status_code == 200, response.text
    return _token_from(response.json()["deep_link"])


@pytest.fixture
def candidate(client):
    return _register_candidate(client, "jane@example.com")


def _register_candidate(client, email):
    response = client.post(
        "/api/candidate/auth/register",
        json={"email": email, "full_name": "Jane", "password": "CandidatePass1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    client.post(
        "/api/candidate/auth/verify-email",
        json={
            "token": create_candidate_email_verification_token(body["candidate"]["id"]),
            "registration_key": body["registration_key"],
        },
    )
    return {
        "id": body["candidate"]["id"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


# --- API ---------------------------------------------------------------------


def test_status_reports_disabled_bot(client, user):
    response = client.get("/api/telegram/hr/link", headers=user["headers"])
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["linked"] is False


def test_link_token_requires_configured_bot(client, user):
    response = client.post("/api/telegram/hr/link-token", headers=user["headers"])
    assert response.status_code == 503


def test_endpoints_require_authentication(client, telegram_on):
    assert client.get("/api/telegram/hr/link").status_code == 401
    assert client.post("/api/telegram/candidate/link-token").status_code == 401


def test_tokens_cannot_cross_identities(client, user, candidate, telegram_on):
    assert client.get("/api/telegram/candidate/link", headers=user["headers"]).status_code == 401
    assert client.get("/api/telegram/hr/link", headers=candidate["headers"]).status_code == 401


def test_only_digest_of_token_is_stored(client, user, telegram_on, db_session):
    raw = _issue(client, user["headers"])
    stored = db_session.query(TelegramLinkToken).one()
    assert stored.token_hash == hash_token(raw)
    assert raw not in stored.token_hash


def test_hr_full_link_and_unlink_flow(client, user, telegram_on, db_session):
    raw = _issue(client, user["headers"])

    reply = actions.start(_profile(), raw)
    assert "HR" in reply and user["email"] in reply

    status = client.get("/api/telegram/hr/link", headers=user["headers"]).json()
    assert status["enabled"] is True and status["linked"] is True
    assert status["username"] == "jane_tg" and status["bot_username"] == "ra_test_bot"

    actions_in_log = {row.action for row in db_session.query(AuditLog).all()}
    assert "TELEGRAM_LINKED" in actions_in_log

    assert client.delete("/api/telegram/hr/link", headers=user["headers"]).status_code == 204
    assert client.get("/api/telegram/hr/link", headers=user["headers"]).json()["linked"] is False
    assert client.delete("/api/telegram/hr/link", headers=user["headers"]).status_code == 404


def test_candidate_link_flow(client, candidate, telegram_on, db_session):
    raw = _issue(client, candidate["headers"], kind="candidate")
    reply = actions.start(_profile(language_code="en"), raw)
    assert "candidate account" in reply

    link = db_session.query(TelegramLink).one()
    assert link.kind == TelegramAccountKind.CANDIDATE
    assert link.candidate_account_id == candidate["id"] and link.user_id is None
    assert link.language == "en"


def test_one_telegram_account_can_hold_hr_and_candidate_links(
    client, user, candidate, telegram_on, db_session
):
    actions.start(_profile(), _issue(client, user["headers"]))
    actions.start(_profile(), _issue(client, candidate["headers"], kind="candidate"))
    assert db_session.query(TelegramLink).count() == 2
    reply = actions.status(_profile())
    assert "HR" in reply and "Nomzod" in reply


# --- token rules -------------------------------------------------------------


def test_token_is_single_use(client, user, telegram_on):
    raw = _issue(client, user["headers"])
    actions.start(_profile(), raw)
    assert "ishlatilgan" in actions.start(_profile(telegram_user_id=999), raw)


def test_new_token_supersedes_older_one(client, user, telegram_on):
    first = _issue(client, user["headers"])
    second = _issue(client, user["headers"])
    assert "ishlatilgan" in actions.start(_profile(), first)
    assert "✅" in actions.start(_profile(), second)


def test_expired_token_is_rejected(client, user, telegram_on, db_session):
    raw = _issue(client, user["headers"])
    token = db_session.query(TelegramLinkToken).one()
    token.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    assert "muddati" in actions.start(_profile(), raw)
    assert db_session.query(TelegramLink).count() == 0


def test_unknown_token_is_rejected(telegram_on):
    with pytest.raises(linking.LinkTokenError) as exc:
        from app.core.database import SessionLocal

        with SessionLocal() as db:
            linking.consume_link_token(db, "not-a-real-token", _profile())
    assert exc.value.code == "invalid"


def test_deactivated_account_cannot_link(client, user, telegram_on, db_session):
    raw = _issue(client, user["headers"])
    db_session.get(User, user["id"]).is_active = False
    db_session.commit()
    assert "⛔" in actions.start(_profile(), raw)


def test_relinking_moves_the_chat(client, user, telegram_on, db_session):
    actions.start(_profile(telegram_user_id=1), _issue(client, user["headers"]))
    actions.start(_profile(telegram_user_id=2), _issue(client, user["headers"]))
    links = db_session.query(TelegramLink).all()
    assert [link.telegram_user_id for link in links] == [2]


def test_same_telegram_user_moves_between_hr_accounts(
    client, user, other_user, telegram_on, db_session
):
    actions.start(_profile(), _issue(client, user["headers"]))
    reply = actions.start(_profile(), _issue(client, other_user["headers"]))
    links = db_session.query(TelegramLink).all()
    assert [link.user_id for link in links] == [other_user["id"]]
    # The bot says which account was pushed out.
    assert other_user["email"] in reply and user["email"] in reply and "uzildi" in reply


def test_relinking_the_same_or_other_kind_replaces_nothing(client, user, candidate, telegram_on):
    actions.start(_profile(), _issue(client, user["headers"]))
    again = actions.start(_profile(), _issue(client, user["headers"]))
    assert "ℹ️" not in again
    # Same email, other kind: both links stay, nothing is "replaced".
    candidate_reply = actions.start(_profile(), _issue(client, candidate["headers"], kind="candidate"))
    assert "ℹ️" not in candidate_reply


# --- bot commands ------------------------------------------------------------


def test_start_without_token_greets_unlinked_user(telegram_on):
    assert "Sozlamalar" in actions.start(_profile(), None)
    assert "Настройки" in actions.start(_profile(language_code="ru"), None)


def test_start_without_token_shows_status_when_linked(client, user, telegram_on):
    actions.start(_profile(), _issue(client, user["headers"]))
    home = actions.start(_profile(), None)
    assert user["email"] in home and "Jane" in home


HR_MENU = ["hr:ls:all:0:0", "hr:new:0", "hr:jl:0", "hr:ivl:today:0", "hr:st:7d"]


def _callbacks(buttons):
    return [button["callback_data"] for row in buttons for button in row]


def test_home_buttons_follow_linked_accounts(client, user, candidate, telegram_on):
    def callbacks(role=None):
        return _callbacks(actions.home_buttons(_profile(), role))

    assert callbacks() == []
    actions.start(_profile(), _issue(client, candidate["headers"], kind="candidate"))
    # One account: its menu straight away, no picker and no switch.
    assert callbacks() == ["apps:0", "cfg:open:candidate"]
    assert callbacks("hr") == ["apps:0", "cfg:open:candidate"]
    actions.start(_profile(), _issue(client, user["headers"]))
    # Both accounts: ask which one, then each menu offers the other.
    assert callbacks() == ["home:hr", "home:candidate", "cfg:open"]
    assert callbacks("hr") == [*HR_MENU, "cfg:open:hr", "home:candidate"]
    assert callbacks("candidate") == ["apps:0", "cfg:open:candidate", "home:hr"]
    assert callbacks("admin") == ["home:hr", "home:candidate", "cfg:open"]


def test_home_screen_with_both_accounts(client, user, candidate, telegram_on):
    actions.start(_profile(), _issue(client, user["headers"]))
    actions.start(_profile(), _issue(client, candidate["headers"], kind="candidate"))

    picker = actions.home(_profile())
    assert "Qaysi akkaunt" in picker.text
    assert user["email"] in picker.text and "jane@example.com" in picker.text
    assert actions.start(_profile(), None) == picker.text

    hr_menu = actions.home(_profile(), "hr")
    assert "HR menyusi" in hr_menu.text and user["email"] in hr_menu.text
    assert "jane@example.com" not in hr_menu.text

    candidate_menu = actions.home(_profile(language_code="en"), "candidate")
    assert "Candidate menu" in candidate_menu.text and "jane@example.com" in candidate_menu.text
    assert _callbacks(candidate_menu.buttons)[-1] == "home:hr"


def test_same_email_hr_and_candidate_accounts_share_one_telegram(client, user, telegram_on, db_session):
    same_email = _register_candidate(client, user["email"])
    actions.start(_profile(), _issue(client, user["headers"]))
    reply = actions.start(_profile(), _issue(client, same_email["headers"], kind="candidate"))
    assert "ℹ️" not in reply
    assert db_session.query(TelegramLink).count() == 2

    picker = actions.home(_profile())
    assert f"HR: <b>{user['email']}</b>" in picker.text
    assert f"Nomzod: <b>{user['email']}</b>" in picker.text
    assert _callbacks(picker.buttons) == ["home:hr", "home:candidate", "cfg:open"]


def test_home_screen_with_one_account_shows_its_menu(client, user, telegram_on):
    assert "Sozlamalar" in actions.home(_profile()).text
    actions.start(_profile(), _issue(client, user["headers"]))
    reply = actions.home(_profile(), "candidate")
    assert "HR menyusi" in reply.text and "Qaysi akkaunt" not in reply.text
    assert _callbacks(reply.buttons) == [*HR_MENU, "cfg:open:hr"]


def test_bot_unlink_with_one_account_drops_it_at_once(client, user, telegram_on, db_session):
    actions.start(_profile(), _issue(client, user["headers"]))
    reply = actions.unlink(_profile())
    assert "uzildi" in reply.text and reply.buttons == []
    assert db_session.query(TelegramLink).count() == 0
    assert "yo'q" in actions.unlink(_profile()).text


def _link_both(client, user, candidate):
    actions.start(_profile(), _issue(client, user["headers"]))
    actions.start(_profile(), _issue(client, candidate["headers"], kind="candidate"))


def test_bot_unlink_with_both_accounts_asks_which(client, user, candidate, telegram_on, db_session):
    _link_both(client, user, candidate)
    reply = actions.unlink(_profile())
    assert user["email"] in reply.text and "jane@example.com" in reply.text
    assert _callbacks(reply.buttons) == ["unl:hr", "unl:candidate", "unl:all", "unl:keep"]
    assert db_session.query(TelegramLink).count() == 2

    assert "Bekor" in actions.unlink_choice(_profile(), "keep").text
    assert db_session.query(TelegramLink).count() == 2

    reply = actions.unlink_choice(_profile(), "hr")
    assert "HR akkauntidan uzildi" in reply.text and "jane@example.com" in reply.text
    remaining = db_session.query(TelegramLink).all()
    assert [link.kind for link in remaining] == [TelegramAccountKind.CANDIDATE]
    # A stale button for the account already gone changes nothing.
    assert "yo'q" in actions.unlink_choice(_profile(), "hr").text


def test_bot_unlink_both_and_unknown_choice(client, user, candidate, telegram_on, db_session):
    _link_both(client, user, candidate)
    assert "Xatolik" in actions.unlink_choice(_profile(), "admin").text
    assert db_session.query(TelegramLink).count() == 2
    assert "uzildi" in actions.unlink_choice(_profile(), "all").text
    assert db_session.query(TelegramLink).count() == 0


def test_unlink_audits_only_the_removed_account(client, user, candidate, telegram_on, db_session):
    _link_both(client, user, candidate)
    actions.unlink_choice(_profile(), "candidate")
    unlinked = [row for row in db_session.query(AuditLog).all() if row.action == "TELEGRAM_UNLINKED"]
    assert len(unlinked) == 1 and unlinked[0].details["kind"] == "candidate"


def _tg_user():
    return MagicMock(id=TG_USER, username="jane_tg", first_name="Jane", language_code="uz")


def _callback(data):
    query = MagicMock(data=data, from_user=_tg_user())
    query.answer = AsyncMock()
    query.message.chat.id = TG_USER
    query.message.edit_text = AsyncMock()
    query.message.answer = AsyncMock()
    return query


def test_role_buttons_through_the_handler(client, user, candidate, telegram_on):
    _link_both(client, user, candidate)
    query, state = _callback("home:candidate"), MagicMock(set_state=AsyncMock())
    asyncio.run(handlers.on_home_callback(query, state))

    state.set_state.assert_awaited_once_with(None)
    text = query.message.edit_text.await_args.args[0]
    markup = query.message.edit_text.await_args.kwargs["reply_markup"]
    assert "Nomzod menyusi" in text
    assert [button.callback_data for row in markup.inline_keyboard for button in row] == [
        "apps:0",
        "cfg:open:candidate",
        "home:hr",
    ]
    query.answer.assert_awaited_once()


def test_unlink_through_the_handlers(client, user, candidate, telegram_on, db_session):
    _link_both(client, user, candidate)
    message = MagicMock(from_user=_tg_user())
    message.chat.id = TG_USER
    message.answer = AsyncMock()
    asyncio.run(handlers.on_unlink(message))
    markup = message.answer.await_args.kwargs["reply_markup"]
    assert "unl:candidate" in [button.callback_data for row in markup.inline_keyboard for button in row]

    query = _callback("unl:candidate")
    asyncio.run(handlers.on_unlink_callback(query))
    assert "nomzod akkauntidan uzildi" in query.message.edit_text.await_args.args[0]
    assert [link.kind for link in db_session.query(TelegramLink).all()] == [TelegramAccountKind.HR]


def test_texts_have_the_same_keys_in_every_language():
    from app.bot.texts import TEXTS

    keys = set(TEXTS["uz"])
    for lang in ("kiril", "ru", "en"):
        assert set(TEXTS[lang]) == keys, lang


def test_status_hides_deactivated_accounts(client, user, telegram_on, db_session):
    actions.start(_profile(), _issue(client, user["headers"]))
    db_session.get(User, user["id"]).is_active = False
    db_session.commit()
    assert "ulanmagan" in actions.status(_profile())


def test_language_normalisation():
    assert linking.normalize_language("ru-RU") == "ru"
    assert linking.normalize_language("de") == "uz"
    assert linking.normalize_language("uz-Cyrl") == "kiril"
    assert linking.normalize_language("uz_Cyrl_UZ") == "kiril"
    assert linking.normalize_language("kiril") == "kiril"
    assert linking.normalize_language(None) == "uz"


def test_home_screen_keeps_the_notification_language_in_step(client, user, telegram_on, db_session):
    """Notifications use the stored language; the bot replies in Telegram's
    current one. Opening the menu brings the stored one up to date."""
    actions.start(_profile(language_code="en"), _issue(client, user["headers"]))
    link = db_session.query(TelegramLink).one()
    assert link.language == "en"

    actions.home(_profile(language_code="ru"))
    db_session.refresh(link)
    assert link.language == "ru"

    # Telegram does not always send a language: keep the last known one.
    actions.home(_profile(language_code=None))
    db_session.refresh(link)
    assert link.language == "ru"

"""Several API worker processes (``WEB_CONCURRENCY``) may start at the same time.

Each runs the startup steps. The ones that write (schema, configured
superuser, cleanup) are serialized by a PostgreSQL advisory lock, and a
database created by another process at the same moment is not an error.
"""

import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, ProgrammingError

from app import main
from app.core.config import settings
from app.core.database import SessionLocal
from app.crud import user as user_crud
from app.models.user import User

SUPERUSER = "startup.race@example.com"


def _run_in_threads(target, count=2):
    errors: list[BaseException] = []
    barrier = threading.Barrier(count)

    def run():
        try:
            barrier.wait(timeout=10)
            target()
        except BaseException as exc:  # noqa: BLE001 -- reported by the test
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads), "a startup thread hung"
    return errors


def test_startup_lock_lets_one_process_in_at_a_time():
    inside = 0
    most_inside = 0
    guard = threading.Lock()

    def step():
        nonlocal inside, most_inside
        with main.startup_lock():
            with guard:
                inside += 1
                most_inside = max(most_inside, inside)
            time.sleep(0.2)
            with guard:
                inside -= 1

    assert _run_in_threads(step, count=3) == []
    assert most_inside == 1


def test_parallel_startups_create_the_configured_superuser_once(monkeypatch):
    monkeypatch.setattr(settings, "SUPERUSER_EMAIL", SUPERUSER)
    monkeypatch.setattr(settings, "SUPERUSER_PASSWORD", "a-long-startup-password")
    real_lookup = user_crud.get_user_by_email

    def slow_lookup(db, email):
        # Widen the window between "not there yet" and "create it".
        found = real_lookup(db, email)
        time.sleep(0.3)
        return found

    monkeypatch.setattr(user_crud, "get_user_by_email", slow_lookup)
    # The schema is ready; its own lock would also stagger the threads and
    # hide the race this test is about.
    monkeypatch.setattr(main, "prepare_schema", lambda *args, **kwargs: None)

    def start_up():
        with main.startup_lock():
            main._prepare_schema_and_seed_superuser()
            main._cleanup_expired_pending()

    assert _run_in_threads(start_up) == []
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(User).where(User.email == SUPERUSER))
        is_admin = db.scalar(select(User.is_superuser).where(User.email == SUPERUSER))
    assert count == 1
    assert is_admin is True


def _create_database_failing_with(error):
    admin_engine = MagicMock()
    admin_engine.connect.return_value.__enter__.return_value.execute.side_effect = error
    return patch("sqlalchemy.create_engine", return_value=admin_engine), admin_engine


def _db_error(cls, sqlstate=None, pgcode=None):
    orig = Exception("database error")
    orig.sqlstate = sqlstate
    orig.pgcode = pgcode
    return cls("CREATE DATABASE", {}, orig)


@pytest.mark.parametrize(
    "error",
    [
        _db_error(ProgrammingError, sqlstate="42P04"),  # psycopg 3
        _db_error(ProgrammingError, pgcode="42P04"),  # psycopg2
    ],
)
def test_database_created_by_another_process_is_not_an_error(error):
    creating, admin_engine = _create_database_failing_with(error)
    with patch.object(main.engine, "raw_connection", side_effect=Exception("does not exist")), creating:
        main._ensure_database()  # no exception

    admin_engine.dispose.assert_called_once()


def test_other_database_creation_errors_still_stop_the_start():
    creating, admin_engine = _create_database_failing_with(
        _db_error(OperationalError, sqlstate="28P01")  # bad password
    )
    with patch.object(main.engine, "raw_connection", side_effect=Exception("does not exist")), creating:
        with pytest.raises(RuntimeError, match="could not be created"):
            main._ensure_database()

    admin_engine.dispose.assert_called_once()

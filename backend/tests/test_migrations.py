"""Startup schema preparation (``app.core.migrations``).

The API used to run a bare ``create_all`` at startup, which on an unmigrated
database created new tables next to the old ones (e.g. an empty
``applications`` table beside ``workers``) and split the data. These tests
pin the replacement behaviour on the test database.
"""

import pytest
from alembic import command
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.core.database import engine
from app.core.migrations import (
    SchemaOutOfDateError,
    _alembic_config,
    head_revision,
    prepare_schema,
)

PREVIOUS_REVISION = "e8a3c6f1b2d9"


def _current_revision() -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _stamp(revision: str) -> None:
    with engine.connect() as conn:
        command.stamp(_alembic_config(conn), revision)
        conn.commit()


@pytest.fixture
def restore_head():
    yield
    _stamp("head")


def test_startup_leaves_the_schema_at_head():
    assert _current_revision() == head_revision()


def test_at_head_is_a_no_op():
    prepare_schema(engine, auto_migrate=False)
    assert _current_revision() == head_revision()


def test_behind_head_is_refused_without_auto_migrate(restore_head):
    _stamp(PREVIOUS_REVISION)
    with pytest.raises(SchemaOutOfDateError, match="alembic upgrade head"):
        prepare_schema(engine, auto_migrate=False)
    # Refusing must not touch the schema.
    assert _current_revision() == PREVIOUS_REVISION


def test_behind_head_is_migrated_with_auto_migrate(restore_head):
    _stamp(PREVIOUS_REVISION)
    prepare_schema(engine, auto_migrate=True)
    assert _current_revision() == head_revision()


def test_unversioned_database_with_tables_is_refused(restore_head):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
    with pytest.raises(SchemaOutOfDateError, match="no Alembic revision"):
        prepare_schema(engine, auto_migrate=True)


def test_migration_session_settings_do_not_leak_into_the_pool():
    prepare_schema(engine, auto_migrate=False)
    with engine.connect() as conn:
        assert conn.execute(text("SHOW lock_timeout")).scalar() == "0"


# --- python -m app.core.migrations: the pre-deployment step --------------------------


def test_migrate_command_brings_a_lagging_schema_to_head(restore_head):
    from app.core.migrations import main

    _stamp(PREVIOUS_REVISION)
    assert main() == 0
    assert _current_revision() == head_revision()


def test_migrate_command_refuses_an_unversioned_schema(restore_head):
    from app.core.migrations import main

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
    assert main() == 1


def test_migrate_command_builds_an_empty_database():
    """The first production deploy: `alembic upgrade head` alone cannot do this,
    because the migration chain starts from a schema older than Alembic."""
    from sqlalchemy import create_engine, inspect
    from app.core.migrations import main

    name = "resume_analyzer_fresh_deploy_check"
    url = engine.url  # a URL object: str() would mask the password
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    fresh = create_engine(url.set(database=name))
    try:
        # A bare `alembic upgrade head` fails on the empty database ...
        with fresh.connect() as conn:
            with pytest.raises(Exception, match="users"):
                command.upgrade(_alembic_config(conn), "head")
            conn.rollback()
        # ... while the migrate command creates and stamps the schema.
        assert main(fresh) == 0
        with fresh.connect() as conn:
            assert inspect(conn).has_table("users") and inspect(conn).has_table("applications")
            assert MigrationContext.configure(conn).get_current_revision() == head_revision()
        # Running it again (the next release) is a no-op.
        assert main(fresh) == 0
    finally:
        fresh.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()

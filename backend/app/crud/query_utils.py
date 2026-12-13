"""Small query helpers shared by the CRUD listings."""

from typing import Any, TypeVar, cast

from sqlalchemy import ColumnElement, CursorResult, Result, Select, func, select, true
from sqlalchemy.orm import Session

T = TypeVar("T")

#: A SELECT of any row shape (``Select`` is generic over the row's columns).
AnySelect = Select[*tuple[Any, ...]]


def affected_rows(result: Result[*tuple[Any, ...]]) -> int:
    """Rows matched by an executed UPDATE/DELETE.

    ``Session.execute`` is typed as returning ``Result``; for DML it is a
    ``CursorResult``, which carries ``rowcount``.
    """
    return cast(CursorResult[*tuple[Any, ...]], result).rowcount or 0


def owner_filter(column: Any, owner_id: int | None) -> ColumnElement[bool]:
    """``column == owner_id``, or no restriction when ``owner_id`` is ``None``.

    ``None`` is the organisation-wide scope of an admin session (see
    ``dependencies.auth.AccessScope``); an HR user always passes their own id.
    """
    return true() if owner_id is None else column == owner_id


def escape_like(value: str) -> str:
    """Escape LIKE wildcards so user input only ever matches literally.

    The value is still passed as a bound parameter (never interpolated into
    SQL); this only stops ``%`` / ``_`` typed into a search box from acting as
    wildcards. Use together with ``ilike(pattern, escape="\\\\")``.
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains_pattern(value: str) -> str:
    """``%value%`` pattern for a case-insensitive "contains" search."""
    return f"%{escape_like(value.strip())}%"


def paginate(db: Session, stmt: AnySelect, page: int, limit: int) -> tuple[list[Any], int]:
    """Run ``stmt`` for one page and return ``(rows, total)``.

    The total is counted over the same filtered statement (ordering removed)
    so the pagination bar always matches the rows the filters select.
    """
    total = db.execute(
        select(func.count()).select_from(stmt.order_by(None).subquery())
    ).scalar_one()
    rows = db.execute(stmt.offset((page - 1) * limit).limit(limit)).all()
    return list(rows), int(total)

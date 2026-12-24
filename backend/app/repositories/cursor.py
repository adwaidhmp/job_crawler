"""Cursor pagination: “the next items after this one” instead of page numbers.

A cursor holds the sort values of the last item that was returned. New or removed rows therefore never make the next part repeat or skip an item.
"""
import base64
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import ColumnElement, Select, and_, false, or_
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class Key:
    """One sort column. Empty values come last. The last key of a list must be unique."""
    column: ColumnElement
    descending: bool = True
    nullable: bool = False

    def order(self) -> ColumnElement:
        order = self.column.desc() if self.descending else self.column.asc()
        return order.nulls_last() if self.nullable else order

    def equals(self, value: Any) -> ColumnElement[bool]:
        return self.column.is_(None) if value is None else self.column == value

    def after(self, value: Any) -> ColumnElement[bool]:
        if value is None:
            return false()
        beyond = self.column < value if self.descending else self.column > value
        return or_(beyond, self.column.is_(None)) if self.nullable else beyond

    def parse(self, value: Any) -> Any:
        """A value from a cursor, checked against the column, because clients can send anything."""
        if value is None and self.nullable:
            return None
        kind = self.column.type.python_type
        if kind is datetime:
            value = datetime.fromisoformat(value)
            if value.tzinfo is None:
                raise ValueError
        elif kind is float and type(value) is int:
            value = float(value)
        if type(value) is not kind or (kind is int and abs(value) >= 2**31) or (kind is str and "\x00" in value):
            raise ValueError
        return value


def _encode(sort: str, values: list) -> str:
    data = json.dumps([sort, *values], ensure_ascii=False, separators=(",", ":"), default=datetime.isoformat)
    return base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")


def _decode(cursor: str, sort: str, keys: list[Key]) -> list:
    try:
        name, *values = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if name != sort:
            raise ValueError
        return [key.parse(value) for key, value in zip(keys, values, strict=True)]
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "This cursor is not valid for this list. Start again without a cursor.") from exc


async def fetch(db: AsyncSession, query: Select, sort: str, keys: list[Key], cursor: str | None, limit: int) -> tuple[list, str | None]:
    """The rows after the cursor, and the cursor for the rows after those (None at the end)."""
    if cursor:
        values = _decode(cursor, sort, keys)
        query = query.where(or_(*(and_(*(k.equals(v) for k, v in zip(keys[:i], values[:i], strict=True)), keys[i].after(values[i])) for i in range(len(keys)))))
    query = query.add_columns(*(key.column.label(f"cursor_{i}") for i, key in enumerate(keys))).order_by(*(key.order() for key in keys)).limit(limit + 1)
    rows = (await db.execute(query)).all()
    if len(rows) <= limit:
        return rows, None
    return rows[:limit], _encode(sort, [getattr(rows[limit - 1], f"cursor_{i}") for i in range(len(keys))])

"""레코드의 공통 조상과 칸 타입입니다."""

from enum import StrEnum
from typing import Any, cast

from sqlalchemy import ColumnElement, Dialect, Enum, String, TypeDecorator, literal
from sqlalchemy.orm import DeclarativeBase

from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = ["Base", "TsidColumn", "fixed", "text_enum"]


class Base(DeclarativeBase):
    """모든 레코드의 공통 조상입니다."""


class TsidColumn(TypeDecorator[Tsid]):
    """DB 에는 13자 문자열, 코드에는 `Tsid` 입니다."""

    impl = String(13)
    cache_ok = True

    def process_bind_param(self, value: Tsid | str | None, dialect: Dialect) -> str | None:
        return None if value is None else str(value)

    def process_result_value(self, value: Any, dialect: Dialect) -> Tsid | None:
        return None if value is None else parse_tsid(value)


def text_enum(kind: type[StrEnum]) -> Enum:
    """DB 에는 값 문자열을, 코드에는 enum 을 두는 칸 타입을 만듭니다."""
    return Enum(
        kind,
        native_enum=False,
        create_constraint=False,
        length=None,
        values_callable=lambda members: [member.value for member in members],
    )


def fixed(column: Any, value: Any) -> ColumnElement[bool]:
    """값을 SQL 에 바로 넣어 비교합니다. 부분 색인 조건(`WHERE status = 'STARTED'`)과 맞춰야 하는 자리에 씁니다."""
    return cast(ColumnElement[bool], column == literal(value, column.type, literal_execute=True))

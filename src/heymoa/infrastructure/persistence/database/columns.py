"""레코드의 공통 조상과 칸 타입입니다. 문자열 ↔ 우리 타입 변환을 칸이 맡아 리포지토리에서 사라집니다."""

from enum import StrEnum
from typing import Any, cast

from sqlalchemy import ColumnElement, Dialect, Enum, String, TypeDecorator, literal
from sqlalchemy.orm import DeclarativeBase

from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = ["Base", "TsidColumn", "fixed", "text_enum"]


class Base(DeclarativeBase):
    """레코드가 모두 이 조상을 씁니다. checkpoint 표도 레코드로 매핑하지만 모양은 LangGraph 가 정합니다."""


class TsidColumn(TypeDecorator[Tsid]):
    """DB 에는 13자 문자열, 코드에는 `Tsid` 입니다."""

    impl = String(13)
    cache_ok = True

    def process_bind_param(self, value: Tsid | str | None, dialect: Dialect) -> str | None:
        return None if value is None else str(value)

    def process_result_value(self, value: Any, dialect: Dialect) -> Tsid | None:
        return None if value is None else parse_tsid(value)


def text_enum(kind: type[StrEnum]) -> Enum:
    """DB 에는 값 문자열 그대로, 코드에는 enum 입니다. DB 쪽 enum 타입 · 제약은 만들지 않습니다."""
    return Enum(
        kind,
        native_enum=False,
        create_constraint=False,
        length=None,
        values_callable=lambda members: [member.value for member in members],
    )


def fixed(column: Any, value: Any) -> ColumnElement[bool]:
    """값을 SQL 에 박아 넣는 비교입니다. 부분 색인의 조건(`WHERE status = 'STARTED'`)과 맞춰야 하는 자리에 씁니다.

    바인드 인자로 보내면 같은 문장이 준비 문장(prepared statement)이 된 뒤 Postgres 가 그 조건을 부분 색인과
    맞춰 보지 못합니다. `ON CONFLICT … WHERE` 는 오류가 나고, 조회는 부분 색인을 못 탑니다.
    """
    return cast(ColumnElement[bool], column == literal(value, column.type, literal_execute=True))

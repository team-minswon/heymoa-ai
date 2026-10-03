"""레코드의 공통 조상과 칸 타입입니다. 문자열 ↔ 우리 타입 변환을 칸이 맡아 리포지토리에서 사라집니다."""

from enum import StrEnum
from typing import Any

from sqlalchemy import Dialect, Enum, String, TypeDecorator
from sqlalchemy.orm import DeclarativeBase

from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = ["Base", "TsidColumn", "text_enum"]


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

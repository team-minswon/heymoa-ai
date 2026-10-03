"""자체 테이블 레코드의 공통 조상입니다."""

from sqlalchemy.orm import DeclarativeBase

__all__ = ["Base"]


class Base(DeclarativeBase):
    """레코드가 모두 이 조상을 씁니다. checkpoint 표도 레코드로 매핑하지만 모양은 LangGraph 가 정합니다."""

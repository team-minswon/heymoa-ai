"""안건 확정이 ai DB 에 남기는 것 둘입니다. 둘 다 server 원본에서 다시 만들 수 있는 파생입니다."""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS

__all__ = ["AgendaIndexRecord", "AgendaSettleProgressRecord"]


class AgendaIndexRecord(Base):
    """안건 제목 하나와 그 벡터입니다. 명제 색인(`candidate_index`)과 섞지 않습니다."""

    __tablename__ = "agenda_index"

    agenda_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    note_id: Mapped[Tsid] = mapped_column(TsidColumn, index=True)
    title: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)


class AgendaSettleProgressRecord(Base):
    """회의 하나의 회의 중 확정 진행입니다. 실시간 진행 표(`live_context_progress`)와 따로 둡니다."""

    __tablename__ = "agenda_settle_progress"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    settled_batches: Mapped[int] = mapped_column(Integer, default=0)
    """마지막 확정이 반영한, 처리를 마친 묶음 수입니다. 안건 thread 의 주기 커서입니다."""
    relation_settled_batches: Mapped[int] = mapped_column(Integer, default=0)
    """관계 thread 가 마지막으로 반영한, 처리를 마친 묶음 수입니다."""
    endpoint_changes: Mapped[list[list[str]]] = mapped_column(JSONB, default=list)
    """추출이 적용한 끝점 변화 가운데 관계 thread 가 아직 반응하지 않은 것입니다([명제 id, 변화])."""
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """회의 끝 마무리를 마친 시각입니다. 비어 있는 끝난 회의만 마무리 대상입니다."""
    relation_advance_key: Mapped[Tsid | None] = mapped_column(TsidColumn)
    """관계 thread 가 마지막으로 반영한 구간 키(`cycleKey`)입니다. 같은 전진의 재실행을 가립니다."""
    lease_owner: Mapped[Tsid | None] = mapped_column(TsidColumn)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_sequence: Mapped[int | None] = mapped_column(Integer)
    """제목 색인에 마지막으로 반영한 안건 묶음의 sequence 입니다. 안건이 다 사라져도 남아, 늦게 닿은 옛 색인 쓰기를 막습니다."""

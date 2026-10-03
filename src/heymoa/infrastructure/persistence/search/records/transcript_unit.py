from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS
from heymoa.infrastructure.persistence.search.records.transcript_unit_segment import (
    TranscriptUnitSegmentRecord,
)

__all__ = ["TranscriptUnitRecord"]


class TranscriptUnitRecord(Base):
    __tablename__ = "transcript_units"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(13))
    kind: Mapped[str] = mapped_column(String(16))
    from_sequence: Mapped[int | None] = mapped_column(BigInteger)
    to_sequence: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int | None] = mapped_column(BigInteger)
    run_key: Mapped[str | None] = mapped_column(String(13))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_status: Mapped[str] = mapped_column(Text, default="PENDING")
    candidate_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)
    segment_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    """되돌린 옛 앱이 읽는 칸입니다. 정본은 `segments` 이고, 다음 배포가 지울 때 같이 지웁니다."""
    segments: Mapped[list[TranscriptUnitSegmentRecord]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TranscriptUnitSegmentRecord.ordinal",
    )

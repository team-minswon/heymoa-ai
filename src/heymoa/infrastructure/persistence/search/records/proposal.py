from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS, EmbeddingStatus

__all__ = ["ProposalIndexRecord"]


class ProposalIndexRecord(Base):
    """명제를 표면 · 의미 축으로 재는 색인 행입니다. 명제의 정본은 스냅숏입니다."""

    __tablename__ = "candidate_index"

    candidate_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    created_sequence: Mapped[int] = mapped_column(BigInteger)
    """이 명제를 낳은 구간입니다."""
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_status: Mapped[str] = mapped_column(Text, default=EmbeddingStatus.PENDING)

    revision: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(8))
    close_reason: Mapped[str | None] = mapped_column(String(16))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    """옛 앱이 읽던 포기 표식 칸입니다. 상태 칸과 같이 움직입니다."""

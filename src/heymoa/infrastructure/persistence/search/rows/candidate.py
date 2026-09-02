from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS

__all__ = ["CandidateIndexRecord"]


class CandidateIndexRecord(Base):
    """피드가 쌓는 후보 색인입니다. 정본은 server 이고 이것은 선별용 구체화입니다."""

    __tablename__ = "candidate_index"

    candidate_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    revision: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(8))
    close_reason: Mapped[str | None] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_sequence: Mapped[int] = mapped_column(BigInteger)
    evidence_sequences: Mapped[list[int]] = mapped_column(ARRAY(BigInteger))
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)

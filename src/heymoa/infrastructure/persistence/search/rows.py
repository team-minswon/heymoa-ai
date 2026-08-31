from typing import Any, Protocol

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base

__all__ = [
    "DIMENSIONS",
    "CandidateIndexRow",
    "Embeddings",
    "TranscriptEmbeddingRow",
    "TranscriptUnitRow",
]

DIMENSIONS = 1536
"""마이그레이션이 만드는 컬럼과 같아야 합니다."""


class Embeddings(Protocol):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


class TranscriptEmbeddingRow(Base):
    """벡터 레인과 trigram 레인이 같은 행을 읽습니다."""

    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(32), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(BigInteger)
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))


class TranscriptUnitRow(Base):
    """전사에서 파생한 단위 하나입니다. live 의 배치와 분석 lane 의 chunk 가 같이 삽니다.

    질의 축(`text`·`embedding`·sequence 범위·`kind`)만 컬럼이고, 나머지 속성은
    `attributes` 로 갑니다. 속성이 늘 때마다 마이그레이션이 되지 않게 하려는 것입니다.
    """

    __tablename__ = "transcript_units"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    segment_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    from_sequence: Mapped[int | None] = mapped_column(BigInteger)
    to_sequence: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    candidate_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)


class CandidateIndexRow(Base):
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

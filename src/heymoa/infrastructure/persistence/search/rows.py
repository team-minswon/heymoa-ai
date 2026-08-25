from typing import Protocol

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base

__all__ = ["DIMENSIONS", "Embeddings", "TranscriptEmbeddingRow"]

DIMENSIONS = 1536
"""임베딩 차원입니다. 마이그레이션이 만드는 컬럼과 같아야 합니다."""


class Embeddings(Protocol):
    """텍스트를 벡터로 옮기는 쪽의 최소 모양입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


class TranscriptEmbeddingRow(Base):
    """조각 하나. 벡터 레인과 trigram 레인이 같은 행을 읽습니다."""

    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(32), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(BigInteger)
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))

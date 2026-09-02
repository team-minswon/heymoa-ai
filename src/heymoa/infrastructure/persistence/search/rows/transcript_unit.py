from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS

__all__ = ["TranscriptUnitRecord"]


class TranscriptUnitRecord(Base):
    """전사에서 파생한 단위 하나입니다. live 의 배치와 분석 lane 의 chunk 가 같이 삽니다.

    검색면 `text` 는 이 단위를 이루는 발화에서 파생합니다 — 둘이 갈릴 수 없게 방향을
    한쪽으로 정해 둔 것입니다. 발화 자체는 `TranscriptUnitSegmentRecord` 가 갖습니다.
    """

    __tablename__ = "transcript_units"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(13))
    kind: Mapped[str] = mapped_column(String(16))
    segment_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    from_sequence: Mapped[int | None] = mapped_column(BigInteger)
    to_sequence: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int | None] = mapped_column(BigInteger)
    run_key: Mapped[str | None] = mapped_column(String(13))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_status: Mapped[str] = mapped_column(Text)
    candidate_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)

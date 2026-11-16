from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn

__all__ = ["DeletedNoteRecord", "TranscriptEmbeddingRecord"]


class DeletedNoteRecord(Base):
    """삭제 이후 도착한 회의 데이터의 재저장을 막는 표식입니다."""

    __tablename__ = "deleted_notes"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TranscriptEmbeddingRecord(Base):
    """옛 전사 임베딩 표입니다. 되돌린 옛 앱이 쓰는 동안 지울 때 같이 지우려고 두 칸만 맵니다."""

    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    note_id: Mapped[str] = mapped_column(String(32))

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.database.columns import Base

__all__ = ["TranscriptUnitSegmentRecord"]


class TranscriptUnitSegmentRecord(Base):
    __tablename__ = "transcript_unit_segments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    unit_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("transcript_units.id", ondelete="CASCADE")
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    segment_id: Mapped[str] = mapped_column(String(13))
    sequence: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int | None] = mapped_column(BigInteger)

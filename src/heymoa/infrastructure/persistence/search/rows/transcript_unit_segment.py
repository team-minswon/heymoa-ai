from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base

__all__ = ["TranscriptUnitSegmentRecord"]


class TranscriptUnitSegmentRecord(Base):
    """단위 하나를 이루는 전사 세그먼트입니다. 본문과 세그먼트 식별자가 같은 행에 있습니다.

    배열 둘로 나눠 두면 이어 붙인 문자로 되쪼개는 수밖에 없고, 발화 본문에 그 문자가
    없다는 것을 아무것도 강제하지 않습니다.
    """

    __tablename__ = "transcript_unit_segments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    unit_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("transcript_units.id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    segment_id: Mapped[str] = mapped_column(String(13))
    sequence: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int | None] = mapped_column(BigInteger)

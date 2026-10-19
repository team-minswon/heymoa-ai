from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn

__all__ = ["DeletedNoteRecord"]


class DeletedNoteRecord(Base):
    """삭제 이후 도착한 회의 데이터의 재저장을 막는 표식입니다."""

    __tablename__ = "deleted_notes"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

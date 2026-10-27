"""회의록 항목 색인 행입니다 (APP-1462)."""

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS

__all__ = ["MeetingRecordItemRecord", "MeetingRecordVersionRecord"]


class MeetingRecordItemRecord(Base):
    """승인한 회의의 회의록 전용 항목 하나와 그 벡터입니다. 서버 원본에서 언제든 다시 만들 수 있습니다.

    검색에 쓰는 것만 둡니다. 담당·기한·근거는 server 가 정본에서 읽어 붙입니다.
    """

    __tablename__ = "meeting_record_index"

    project_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    revision: Mapped[int] = mapped_column(BigInteger)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)


class MeetingRecordVersionRecord(Base):
    """색인이 어느 승인 버전까지 따라잡았는지와, 쪽을 쓰기 시작한 가장 새 승인 버전입니다."""

    __tablename__ = "meeting_record_versions"

    project_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    approval_version: Mapped[int | None] = mapped_column(BigInteger)
    replacing_version: Mapped[int] = mapped_column(BigInteger)

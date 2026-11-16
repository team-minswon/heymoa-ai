"""LangGraph 공식 checkpoint 표 셋을 그대로 매핑합니다. 모양을 바꾸면 공식 저장기와 데이터가 안 오갑니다."""

from typing import Any

from sqlalchemy import Integer, LargeBinary, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.database.columns import Base

__all__ = ["CheckpointBlobRecord", "CheckpointRecord", "CheckpointWriteRecord", "TurnFenceRecord"]


class CheckpointRecord(Base):
    """단계 하나의 뼈대입니다. 버전 · 단순 값은 JSONB 에, 나머지 값은 blob 표에 있습니다."""

    __tablename__ = "checkpoints"

    thread_id: Mapped[str] = mapped_column(Text, primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(Text, primary_key=True, default="")
    checkpoint_id: Mapped[str] = mapped_column(Text, primary_key=True)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(Text)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSONB)
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class CheckpointBlobRecord(Base):
    """채널 값 하나를 버전마다 한 번 둡니다. 바뀐 채널만 새 행이 생깁니다."""

    __tablename__ = "checkpoint_blobs"

    thread_id: Mapped[str] = mapped_column(Text, primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(Text, primary_key=True, default="")
    channel: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    blob: Mapped[bytes | None] = mapped_column(LargeBinary)


class CheckpointWriteRecord(Base):
    """단계 사이에 task 가 쓴 값 · 재개 값입니다. 키에 task 가 들어 있어 동시에 써도 겹치지 않습니다."""

    __tablename__ = "checkpoint_writes"

    thread_id: Mapped[str] = mapped_column(Text, primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(Text, primary_key=True, default="")
    checkpoint_id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[str] = mapped_column(Text, primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(Text)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    task_path: Mapped[str] = mapped_column(Text, default="")


class TurnFenceRecord(Base):
    """채팅마다 지금 실행을 소유한 토큰입니다."""

    __tablename__ = "chat_turn_fences"

    chat_id: Mapped[str] = mapped_column(Text, primary_key=True)
    token: Mapped[str] = mapped_column(Text)

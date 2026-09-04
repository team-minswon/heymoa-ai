from typing import Any

from sqlalchemy import BigInteger, Boolean, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.engine import Base


class LiveContextProgressRecord(Base):
    __tablename__ = "live_context_progress"

    note_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    watermark_sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    boundary_sequence: Mapped[int | None] = mapped_column(BigInteger)
    lane_status: Mapped[str] = mapped_column(String(32), default=LaneStatus.ACTIVE.value)
    lane_failure: Mapped[str | None] = mapped_column(Text)
    feed_cursor: Mapped[str | None] = mapped_column(Text)
    """후보 operation 피드를 어디까지 소비했나입니다. 비어 있으면 처음부터 받습니다."""
    feed_stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    """피드를 더 안 받는 회의입니다. 끝까지 받아냈거나 계약 위반으로 그만둔 자리입니다."""


class LiveContextAttemptRecord(Base):
    __tablename__ = "live_context_attempts"

    run_key: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    from_sequence: Mapped[int] = mapped_column(BigInteger)
    to_sequence: Mapped[int] = mapped_column(BigInteger)
    snapshot_key: Mapped[str | None] = mapped_column(Text)
    """새 앱은 안 읽습니다. 되돌린 앱이 payload 있음으로 보게 payload 의 sha256 을 채워 두고 다음 배포에서 지웁니다."""
    status: Mapped[str] = mapped_column(String(32))
    retry_count: Mapped[int]
    republish_count: Mapped[int]
    payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    payload_hash: Mapped[str | None] = mapped_column(Text)
    """`snapshot_key` 와 같습니다."""
    failure: Mapped[str | None] = mapped_column(Text)
    record: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """이 주기에 모델에게 보여 준 것과 거기서 나온 변경입니다. 모양은 `CycleRecord` 가 정합니다."""

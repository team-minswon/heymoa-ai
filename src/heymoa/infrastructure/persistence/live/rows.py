from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """마지막으로 시도를 처리로 닫은 시각입니다. 색인 작업이 이 뒤에 생긴 명제를 넣습니다."""
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """색인 작업이 명제를 넣은 기준 시각입니다. `processed_at` 보다 앞서면 넣을 것이 있습니다."""
    relation_judged: Mapped[list[str]] = mapped_column(ARRAY(String(13)), default=list)
    """관계 판정을 받은 명제입니다. 관계 없음으로 끝난 명제도 들어 있어 다시 묻지 않습니다."""


class LiveContextAttemptRecord(Base):
    """시도 로그의 행 하나입니다. 상태는 셋뿐이고 결과는 덮어쓰지 않습니다."""

    __tablename__ = "live_context_attempts"

    run_key: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    from_sequence: Mapped[int] = mapped_column(BigInteger)
    to_sequence: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(32))
    delivery_count: Mapped[int] = mapped_column(Integer, default=1)
    failure: Mapped[str | None] = mapped_column(Text)
    record: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """이 주기에 모델에게 보여 준 것과 거기서 나온 변경입니다. 모양은 `CycleRecord` 가 정합니다."""
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """대기 칸으로 옮긴 구간을 다시 들 시각입니다. 정합성 폴링이 이 시각이 지난 행을 다시 넣습니다."""
    republished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """다시 넣은 표시입니다. 폴링이 겹쳐 돌아도 한 창에 한 번만 넣게 합니다."""

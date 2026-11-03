from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.live.dispatch import AttemptDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn, text_enum

__all__ = ["LiveAttemptRecord", "LiveProgressRecord", "RelationEventRecord"]


class LiveProgressRecord(Base):
    """회의 하나의 실시간 lane 진행입니다. 표 이름은 옛 기능 이름(`live_context`) 그대로입니다."""

    __tablename__ = "live_context_progress"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    watermark_sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    boundary_sequence: Mapped[int | None] = mapped_column(BigInteger)
    lane_status: Mapped[LaneStatus] = mapped_column(
        text_enum(LaneStatus), default=LaneStatus.ACTIVE
    )
    lane_failure: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """마지막으로 시도를 처리로 닫은 시각입니다. 색인 작업이 이 뒤에 생긴 명제를 넣습니다."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """색인 작업이 명제를 넣은 기준 시각입니다. `processed_at` 보다 앞서면 넣을 것이 있습니다."""
    relation_judged: Mapped[list[str]] = mapped_column(ARRAY(String(13)), default=list)
    """관계 판정을 받은 명제입니다. 관계 없음으로 끝난 명제도 들어 있어 다시 묻지 않습니다."""
    relation_claimed_by: Mapped[Tsid | None] = mapped_column("relation_lease_owner", TsidColumn)
    relation_claimed_until: Mapped[datetime | None] = mapped_column(
        "relation_lease_expires_at", DateTime(timezone=True)
    )
    """관계 흐름을 도는 태스크의 담당이 끝나는 DB 시각입니다. 지나면 다른 태스크가 넘겨받습니다."""
    relation_mark: Mapped[int] = mapped_column(BigInteger, default=0)
    """색인에 열린 명제가 들어올 때마다 오르는 판정 대기 번호입니다. `relation_drained_mark` 보다 크면 대기입니다."""
    relation_drained_mark: Mapped[int] = mapped_column(BigInteger, default=0)
    relation_marked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """마지막으로 표시한 시각입니다. 폴링이 오래 기다린 회의부터 집습니다."""

    def to_progress(self) -> LiveProgressDto:
        return LiveProgressDto(
            note_id=self.note_id,
            watermark_sequence=self.watermark_sequence,
            boundary_sequence=self.boundary_sequence,
            lane_status=self.lane_status,
            lane_failure=self.lane_failure,
            last_progress_at=self.processed_at or self.created_at,
        )


class LiveAttemptRecord(Base):
    """시도 로그의 행 하나입니다. 상태는 셋뿐이고 결과는 덮어쓰지 않습니다."""

    __tablename__ = "live_context_attempts"

    run_key: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    note_id: Mapped[Tsid] = mapped_column(TsidColumn)
    from_sequence: Mapped[int] = mapped_column(BigInteger)
    to_sequence: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[AttemptStatus] = mapped_column(text_enum(AttemptStatus))
    delivery_count: Mapped[int] = mapped_column(Integer, default=1)
    failure: Mapped[str | None] = mapped_column(Text)
    record: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """이 주기에 모델에게 보여 준 것과 거기서 나온 변경입니다. 모양은 `CycleRecord` 가 정합니다."""
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """대기 칸으로 옮긴 구간을 다시 들 시각입니다. 폴링이 이 시각이 지난 구간을 다시 읽어 듭니다."""
    relayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """마지막으로 다시 든 시각입니다. 같은 구간의 재처리 회차를 되짚을 때 봅니다."""

    def to_attempt(self) -> AttemptDto:
        return AttemptDto(
            run_key=self.run_key,
            note_id=self.note_id,
            from_sequence=self.from_sequence,
            to_sequence=self.to_sequence,
            status=self.status,
            delivery_count=self.delivery_count,
            failure=self.failure,
            record=self.record,
            next_attempt_at=self.next_attempt_at,
            started_at=self.started_at,
        )


class RelationEventRecord(Base):
    """관계 작업 원장의 사건 하나입니다. `seq` 는 회의 안에서 0 부터 매긴 이력 위치입니다."""

    __tablename__ = "relation_events"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(16))
    source_proposal_id: Mapped[str] = mapped_column(String(13))
    target_proposal_id: Mapped[str] = mapped_column(String(13))
    kind: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(8))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """판·근거·재판정 유지 여부·병합 원래 끝점입니다. 키 이름은 server wire 와 같습니다."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

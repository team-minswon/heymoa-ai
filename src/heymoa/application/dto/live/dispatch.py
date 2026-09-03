from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

__all__ = [
    "ApplyResult",
    "LiveNoteState",
    "MeetingDiscovery",
    "PreparedApply",
    "PreparedAttempt",
    "LiveProgress",
]


@dataclass(frozen=True, slots=True)
class MeetingDiscovery:
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None


@dataclass(frozen=True, slots=True)
class LiveProgress:
    note_id: Tsid
    watermark_sequence: int
    boundary_sequence: int | None
    lane_status: LaneStatus = LaneStatus.ACTIVE
    lane_failure: str | None = None


@dataclass(frozen=True, slots=True)
class PreparedApply:
    payload: bytes
    payload_hash: str


@dataclass(frozen=True, slots=True)
class PreparedAttempt:
    run_key: Tsid
    note_id: Tsid
    from_sequence: int
    to_sequence: int
    snapshot_key: str | None
    payload: bytes | None
    payload_hash: str | None
    status: AttemptStatus
    retry_count: int
    """payload 를 만들기 **전** 실패 횟수입니다."""
    failure: str | None
    republish_count: int = 0
    """durable payload 를 다시 보낸 횟수입니다.

    **`retry_count` 와 갈라 둡니다.** 합치면 payload 전에 두 번 실패한 attempt 가 첫
    재전송에 바로 상한을 칩니다 — 약속한 세 번이 아니라 한 번 만에 구간을 넘깁니다.
    """

    @property
    def has_payload(self) -> bool:
        # 스냅샷 키는 계약에서 사라져 payload 의 일부가 아닙니다. 칸은 다음 단계가 지웁니다.
        return None not in (self.payload, self.payload_hash)

    def require_shape(self) -> None:
        if self.from_sequence < 0 or self.to_sequence < self.from_sequence or self.retry_count < 0:
            raise ValueError("attempt의 sequence와 retry count가 올바르지 않습니다")

    def require_unresolved_payload(self) -> None:
        """payload 를 가진 **미해결** attempt 입니다. `UNKNOWN_APPLY_RESULT` 도 여기 듭니다.

        **상태까지 봅니다.** payload 만 보면 payload 가 남은 terminal 원장도 재전송 대상이
        되어 끝난 run 의 횟수를 올립니다.
        """
        self.require_shape()
        if not self.status.is_unresolved or not self.has_payload:
            raise ValueError("payload를 가진 미해결 attempt가 필요합니다")

    def require_prepared(self) -> None:
        self.require_shape()
        if self.status is not AttemptStatus.PREPARED or not self.has_payload:
            raise ValueError("완성된 PREPARED attempt가 필요합니다")

    def require_direct_prepared(self) -> None:
        """재시도 없이 바로 준비된 attempt 입니다."""
        self.require_prepared()
        if self.retry_count != 0:
            raise ValueError("direct PREPARED attempt의 retry count는 0이어야 합니다")

    def require_retry(self) -> None:
        """payload 를 만들기 전에 실패해 횟수만 남긴 attempt 입니다."""
        self.require_shape()
        if (
            self.status is not AttemptStatus.RETRYABLE_FAILURE
            or self.snapshot_key is not None
            or self.payload is not None
            or self.payload_hash is not None
            or self.retry_count <= 0
            or self.failure is None
        ):
            raise ValueError("payload 전 RETRYABLE_FAILURE attempt가 필요합니다")


@dataclass(frozen=True, slots=True)
class ApplyResult:
    status: ApplyStatus
    failure: str | None = None


@dataclass(frozen=True, slots=True)
class LiveNoteState:
    """한 note 의 진행 상태와 미해결 attempt 입니다. **둘을 한 번에 읽으려고 묶었습니다.**

    따로 읽으면 활성 회의 수만큼 왕복이 두 배가 됩니다 — 1초마다 도는 폴링이라 그 배수가
    그대로 부하입니다.
    """

    progress: LiveProgress | None
    attempt: PreparedAttempt | None

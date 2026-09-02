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

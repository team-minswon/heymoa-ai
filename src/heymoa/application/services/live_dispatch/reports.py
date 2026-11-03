"""dispatch 한 주기가 무엇을 했나를 관측에 넘기는 모양입니다."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, DeliveryPhase, LaneStatus

_OBSERVABLE_ERROR_TYPES = frozenset(
    {
        # server 의 apply 거절 코드입니다. 목록에 없으면 원장에는 남는데 지표는 none 을 냅니다.
        "CONTEXT_APPLY_INVALID",
        "REJECTED_OUTPUT",
        "REJECTED_STALE",
        "REJECTED_INVALID",
        "IndexError",
        "KeyError",
        "LiveAuthError",
        "LiveContractError",
        "LiveModelBlockedError",
        "LiveModelRetryableError",
        "LiveRecoveryTransientError",
        "LiveRetryableError",
        "LiveSnapshotRequeryError",
        "LiveSnapshotStoppedError",
        "LiveUnknownApplyResultError",
        # 우리가 만든 사유입니다. 열린 시도를 서버가 모르면 `INTERRUPTED` 로 닫습니다.
        "INTERRUPTED",
        # 판정자·관계·색인·연결의 실패 유형입니다. 빠지면 전부 `other` 로 뭉쳐 원인을 못 가립니다.
        "JudgeUnavailableError",
        "RelationJudgeError",
        "RelationLedgerError",
        "HTTPStatusError",
        "ReadTimeout",
        "ConnectError",
        "ConnectTimeout",
        "StorageUnavailableError",
        "StorageTimeoutError",
        "StorageConflictError",
        "StorageRejectedError",
        "ConnectionError",
        "IN_PROGRESS",
        "RuntimeError",
        "TimeoutError",
        "TypeError",
        "ValueError",
    }
)


def observable_error_type(value: str | None) -> str | None:
    """server 가 준 실패 문구를 세정합니다. 목록에 없으면 안 싣습니다 — 전사 본문이
    그대로 올 수 있는 자리라 한 칸으로 모으는 것도 안전하지 않습니다."""
    return value if value in _OBSERVABLE_ERROR_TYPES else None


@dataclass(frozen=True, slots=True)
class ShortlistReport:
    """이번 cycle 의 선별이 무엇으로 몇 칸을 채웠나입니다.

    축별로 셉니다. 한 축이 죽어도 RRF 가 나머지로 답해서 총 개수만으로는 안 드러납니다 —
    임베딩이 안 채워진 회의는 의미 축이 0 인 채로 조용히 두 축으로 돕니다.
    """

    size: int
    unindexed: int
    channels: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class DispatchNoteReport:
    note_id: Tsid
    run_key: Tsid | None = None
    from_sequence: int | None = None
    to_sequence: int | None = None
    gate: BatchGate | None = None
    attempt_status: AttemptStatus | None = None
    lane_status: LaneStatus | None = None
    lock_missed: bool = False
    delivery: "DeliveryPhase | None" = None
    """이 구간을 몇 번째 드는지입니다. 재처리 단계의 실패가 쌓이면 결정적 실패의 신호입니다."""
    error_type: str | None = None
    unit_record_error_type: str | None = None
    cycle_record_error_type: str | None = None
    """주기 기록을 조립하지 못한 유형입니다. 원장 행은 그대로 서고 기록에 오류 종류만 남습니다."""
    endpoint_record_error_type: str | None = None
    """끝점 변화를 연결 워커에 적지 못한 유형입니다. 그 변화에 대한 관계 반응이 빠집니다."""
    index_error_type: str | None = None
    """색인 쓰기나 임베딩이 실패한 유형입니다. 시도 결과와 갈라 셉니다."""
    screened_answers: int = 0
    """답변 규칙이 버린 새 명제 수입니다."""
    screened_judge: int = 0
    """판정자가 문턱 아래로 버린 새 명제 수입니다."""
    judge_truncated: int = 0
    """물음 상한을 넘어 판정 없이 통과한 새 명제 수입니다. 상한을 다시 잡을 신호입니다."""
    judge_error_type: str | None = None
    """판정자가 답하지 못한 유형입니다. 그 cycle 의 새 명제는 전부 통과했습니다."""
    shortlist: "ShortlistReport | None" = None
    note_deleted: bool = False
    """`STOPPED_NOT_FOUND` 인데 삭제 표식이 있습니다. server 가 지운 노트라 경보가 아닙니다."""
    delivery_count: int | None = None
    """이 구간을 몇 번째 들었나입니다. 처리 불가로 닫은 구간의 경보에 싣습니다."""
    closed_unprocessable: bool = False
    """구간을 처리 불가로 닫았습니다. 그 구간의 명제가 비므로 사람이 봐야 합니다."""
    timings: "DispatchTimings" = field(default_factory=lambda: DispatchTimings())


@dataclass(frozen=True, slots=True)
class DispatchTickReport:
    notes: tuple[DispatchNoteReport, ...] = ()
    discovery_blocked: bool = False
    discovery_error_type: str | None = None
    """discovery 가 실패했는데 tick 은 계속 돈 자리입니다.

    없으면 server 장애가 정상 tick 으로 집계됩니다. 재시도 가능한 실패는 빈 목록으로
    바뀌어 `discovery_blocked` 를 안 세우므로, 지표에 남는 것이 여기 하나뿐입니다.
    """

    def has_closed_meeting(self) -> bool:
        """회의 끝 경계까지 처리한 회의가 있는지입니다. 그 회의의 마지막 명제는 색인과 관계가 이어 받습니다."""
        return any(
            note.gate is BatchGate.BOUNDARY and note.attempt_status is AttemptStatus.PROCESSED
            for note in self.notes
        )


@dataclass(slots=True)
class DispatchTimings:
    batch_wait_ms: int | None = None
    segments_fetch_ms: int | None = None
    snapshot_ms: int | None = None
    model_ms: int | None = None
    payload_prepare_ms: int | None = None
    apply_ms: int | None = None
    unit_record_ms: int | None = None
    index_ms: int | None = None
    judge_ms: int | None = None
    recovery_ms: int | None = None
    until_applied_ms: int | None = None
    """시도를 연 때부터 서버 적용이 끝날 때까지입니다. 적용까지 못 갔으면 비웁니다."""
    total_ms: int | None = None

    @contextmanager
    def measure(self, field_name: str, monotonic: Callable[[], float]) -> Generator[None]:
        started = monotonic()
        try:
            yield
        finally:
            elapsed = max(0, round((monotonic() - started) * 1000))
            current = getattr(self, field_name)
            setattr(self, field_name, elapsed + (current or 0))

    def observed(self) -> tuple[tuple[str, int], ...]:
        values = (
            ("batch_wait", self.batch_wait_ms),
            ("segments_fetch", self.segments_fetch_ms),
            ("snapshot", self.snapshot_ms),
            ("model", self.model_ms),
            ("payload_prepare", self.payload_prepare_ms),
            ("apply", self.apply_ms),
            ("unit_record", self.unit_record_ms),
            ("index", self.index_ms),
            ("judge", self.judge_ms),
            ("recovery", self.recovery_ms),
            ("total", self.total_ms),
            ("perceived", self.perceived_ms),
        )
        return tuple((name, value) for name, value in values if value is not None)

    @property
    def perceived_ms(self) -> int | None:
        """배치의 가장 이른 발화가 확정된 때부터 서버 적용이 끝난 때까지, 사용자가 느끼는 지연입니다.

        처리 지연(`total`)과 달리 배치 대기를 담습니다. 목표는 ADR 2026-09-28 에 있습니다.
        """
        if self.batch_wait_ms is None or self.until_applied_ms is None:
            return None
        return self.batch_wait_ms + self.until_applied_ms


@dataclass(frozen=True, slots=True)
class DispatchExecutionReport:
    attempt_status: AttemptStatus | None = None
    lane_status: LaneStatus | None = None
    error_type: str | None = None
    unit_record_error_type: str | None = None
    cycle_record_error_type: str | None = None
    endpoint_record_error_type: str | None = None
    index_error_type: str | None = None
    screened_answers: int = 0
    screened_judge: int = 0
    judge_truncated: int = 0
    judge_error_type: str | None = None
    shortlist: ShortlistReport | None = None
    closed_unprocessable: bool = False
    """더 들어도 안 풀릴 구간이라 변경 없이 처리 불가로 닫았습니다."""
    open_run_key: Tsid | None = None
    """열어 둔 시도가 받은 시도와 다를 때 그 run key 입니다. 처리 불가로 닫는 run 의 결과를 모를 때입니다."""

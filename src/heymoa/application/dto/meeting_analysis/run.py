from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ArchivedRegion",
    "MeetingInputConflictError",
    "MeetingNoteDeletedError",
    "MeetingResultRejectedError",
    "MeetingRun",
    "MeetingRunConflictError",
    "MeetingRunStatus",
]


class MeetingRunConflictError(ValueError):
    """같은 요청의 입력이나 실행 소유권·상태가 충돌합니다."""


class MeetingInputConflictError(MeetingRunConflictError):
    """같은 요청 식별자에 다른 입력이 왔습니다. 다시 받아도 같습니다."""


class MeetingResultRejectedError(Exception):
    """server 가 보관한 요청·결과와 충돌한다고 거절했습니다(callback 409). 다시 보내도 같습니다."""


class MeetingNoteDeletedError(MeetingRunConflictError):
    """server 가 이미 지운 노트의 분석 요청입니다. 받지 않고 행도 만들지 않습니다."""


class MeetingRunStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    RUNNING = "RUNNING"
    TERMINAL = "TERMINAL"


@dataclass(frozen=True, slots=True)
class ArchivedRegion:
    region: AnalysisRegion
    version: Tsid | None
    body: bytes | None
    failure: RegionFailure | None

    def __post_init__(self) -> None:
        if self.failure is None:
            if self.version is None or not self.body:
                raise ValueError("성공 보관에는 결과 버전과 본문이 필요합니다")
        elif self.version is not None or self.body is not None:
            raise ValueError("실패 보관에는 성공 결과를 넣을 수 없습니다")


@dataclass(frozen=True, slots=True)
class MeetingRun:
    request_id: Tsid
    run_id: Tsid
    input_version: str
    requested: frozenset[AnalysisRegion]
    callback_url: str
    snapshot: bytes
    status: MeetingRunStatus
    owner: Tsid | None
    results: tuple[ArchivedRegion, ...]
    note_id: Tsid
    project_id: Tsid
    restarted: bool = False
    """끊긴 실행을 한 번 처음부터 다시 돌렸는지입니다. 두 번째로 끊기면 중단으로 종결합니다."""
    lease_expires_at: datetime | None = None
    """실행 소유자가 이때까지만 실행을 가집니다. 지나면 소유자가 죽은 것으로 보고 다른 태스크가
    넘겨받습니다. 연결을 쥐는 잠금 대신 이 시각으로 겹침을 막습니다."""

    def __post_init__(self) -> None:
        regions = {item.region for item in self.results}
        if len(regions) != len(self.results) or not regions <= self.requested:
            raise ValueError("보관 영역이 중복되거나 요청 범위를 벗어났습니다")
        if not self.requested or not self.snapshot or not self.input_version.strip():
            raise ValueError("실행의 고정 입력과 요청 영역이 필요합니다")
        if self.status is MeetingRunStatus.TERMINAL and regions != self.requested:
            raise ValueError("종결 실행에 요청 영역의 보관 결과가 없습니다")
        if self.status is MeetingRunStatus.ACCEPTED and (
            self.owner is not None or self.results or self.lease_expires_at is not None
        ):
            raise ValueError("접수 실행에는 실행 소유자나 결과, 임대가 없어야 합니다")
        if self.status is MeetingRunStatus.RUNNING and self.owner is None:
            raise ValueError("실행 중 기록에는 소유자가 필요합니다")

    def require_snapshot(self, snapshot: bytes) -> None:
        if self.snapshot != snapshot:
            raise MeetingInputConflictError("동일 요청 식별자의 입력이 다릅니다")

    def start(self, owner: Tsid, lease_expires_at: datetime) -> "MeetingRun":
        if self.status is not MeetingRunStatus.ACCEPTED:
            raise MeetingRunConflictError("접수 상태의 실행만 시작할 수 있습니다")
        return replace(
            self, status=MeetingRunStatus.RUNNING, owner=owner, lease_expires_at=lease_expires_at
        )

    def is_leased(self, now: datetime) -> bool:
        """살아 있는 소유자가 실행 중인지입니다. 임대 시각이 없는 옛 기록은 끊긴 실행으로 봅니다."""
        return (
            self.status is MeetingRunStatus.RUNNING
            and self.lease_expires_at is not None
            and now < self.lease_expires_at
        )

    def renew_lease(self, owner: Tsid, lease_expires_at: datetime) -> "MeetingRun":
        """소유자가 임대 만료 시각을 옮깁니다. 종결한 실행은 그대로이고, 넘겨받힌 실행은 충돌입니다."""
        self._require_owner(owner)
        if self.status is not MeetingRunStatus.RUNNING:
            return self
        return replace(self, lease_expires_at=lease_expires_at)

    def record_region(self, owner: Tsid, result: ArchivedRegion) -> "MeetingRun":
        self._require_owner(owner)
        if result.region not in self.requested:
            raise MeetingRunConflictError("요청하지 않은 영역을 저장할 수 없습니다")
        existing = {item.region: item for item in self.results}
        if result.region in existing:
            if existing[result.region] != result:
                raise MeetingRunConflictError("이미 보관한 영역은 변경할 수 없습니다")
            return self
        if self.status is not MeetingRunStatus.RUNNING:
            raise MeetingRunConflictError("실행 중 상태에서만 결과를 보관할 수 있습니다")
        existing[result.region] = result
        status = (
            MeetingRunStatus.TERMINAL
            if set(existing) == self.requested
            else MeetingRunStatus.RUNNING
        )
        return replace(
            self,
            status=status,
            results=tuple(existing[region] for region in AnalysisRegion if region in existing),
        )

    def interrupt(self, expected_owner: Tsid) -> "MeetingRun":
        self._require_owner(expected_owner)
        if self.status is MeetingRunStatus.TERMINAL:
            return self
        if self.status is not MeetingRunStatus.RUNNING:
            raise MeetingRunConflictError("실행 중 기록만 중단으로 종결할 수 있습니다")
        existing = {item.region: item for item in self.results}
        results = tuple(
            existing[region]
            if region in existing
            else ArchivedRegion(
                region,
                None,
                None,
                RegionFailure(
                    "EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."
                ),
            )
            for region in AnalysisRegion
            if region in self.requested
        )
        return replace(self, status=MeetingRunStatus.TERMINAL, results=results)

    def restart(self, expected_owner: Tsid) -> "MeetingRun":
        """끊긴 실행의 부분 결과를 버리고 접수로 돌립니다. 한 번뿐입니다."""
        self._require_owner(expected_owner)
        if self.status is not MeetingRunStatus.RUNNING or self.restarted:
            raise MeetingRunConflictError("끊긴 실행은 한 번만 다시 돌릴 수 있습니다")
        return replace(
            self,
            status=MeetingRunStatus.ACCEPTED,
            owner=None,
            results=(),
            restarted=True,
            lease_expires_at=None,
        )

    def release(self, expected_owner: Tsid) -> "MeetingRun":
        """우리 종료로 끊긴 실행을 새 접수로 되돌립니다. 재시작 횟수는 쓰지 않습니다."""
        self._require_owner(expected_owner)
        if self.status is not MeetingRunStatus.RUNNING:
            raise MeetingRunConflictError("실행 중 기록만 접수로 되돌릴 수 있습니다")
        return replace(
            self, status=MeetingRunStatus.ACCEPTED, owner=None, results=(), lease_expires_at=None
        )

    def _require_owner(self, owner: Tsid) -> None:
        if self.owner != owner:
            raise MeetingRunConflictError("실행 소유권이 다릅니다")

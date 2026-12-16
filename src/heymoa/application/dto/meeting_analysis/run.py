from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import cast

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.dto.run_claim import holds_claim, take_expired
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ArchivedRegionDto",
    "MeetingNoteDeletedError",
    "MeetingAnalysisRunDto",
    "MeetingRunConflictError",
    "MeetingRunStatus",
]


class MeetingRunConflictError(ValueError):
    """같은 요청의 입력이나 실행 소유권·상태가 충돌합니다."""


class MeetingNoteDeletedError(MeetingRunConflictError):
    """server 가 이미 지운 노트의 분석 요청입니다. 받지 않고 행도 만들지 않습니다."""


class MeetingRunStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    RUNNING = "RUNNING"
    TERMINAL = "TERMINAL"


@dataclass(frozen=True, slots=True)
class ArchivedRegionDto:
    region: AnalysisRegion
    version: Tsid | None
    body: bytes | None
    failure: RegionFailureDto | None

    def __post_init__(self) -> None:
        if self.failure is None:
            if self.version is None or not self.body:
                raise ValueError("성공 보관에는 결과 버전과 본문이 필요합니다")
        elif self.version is not None or self.body is not None:
            raise ValueError("실패 보관에는 성공 결과를 넣을 수 없습니다")


@dataclass(frozen=True, slots=True)
class MeetingAnalysisRunDto:
    request_id: Tsid
    run_id: Tsid
    input_version: str
    requested: frozenset[AnalysisRegion]
    callback_url: str
    snapshot: bytes
    status: MeetingRunStatus
    claimed_by: Tsid | None
    results: tuple[ArchivedRegionDto, ...]
    note_id: Tsid
    project_id: Tsid
    restarted: bool = False
    """끊긴 실행을 한 번 다시 돌렸는지입니다. 두 번째로 끊기면 중단으로 끝냅니다."""
    claimed_until: datetime | None = None
    """실행 소유자가 실행을 가지는 기한입니다.

    갱신이 켜져 있으면 소유자가 주기마다 늘리고, 꺼져 있으면 시작할 때 한 번 적습니다.
    이 시각을 넘긴 실행은 다른 태스크가 넘겨받습니다.
    """

    def __post_init__(self) -> None:
        regions = {item.region for item in self.results}
        if len(regions) != len(self.results) or not regions <= self.requested:
            raise ValueError("보관 영역이 중복되거나 요청 범위를 벗어났습니다")
        if not self.requested or not self.snapshot or not self.input_version.strip():
            raise ValueError("실행의 고정 입력과 요청 영역이 필요합니다")
        if self.status is MeetingRunStatus.TERMINAL and regions != self.requested:
            raise ValueError("종결 실행에 요청 영역의 보관 결과가 없습니다")
        if self.status is MeetingRunStatus.ACCEPTED and (
            self.claimed_by is not None or self.claimed_until is not None
        ):
            raise ValueError("접수 실행에는 실행 소유자나 담당이 없어야 합니다")
        if self.status is MeetingRunStatus.RUNNING and self.claimed_by is None:
            raise ValueError("실행 중 기록에는 소유자가 필요합니다")

    @property
    def pending_regions(self) -> frozenset[AnalysisRegion]:
        """아직 정해지지 않은 요청 영역입니다. 다시 돌 때 이 영역만 만듭니다."""
        return self.requested - {item.region for item in self.results}

    def require_snapshot(self, snapshot: bytes) -> None:
        if self.snapshot != snapshot:
            raise MeetingRunConflictError("동일 요청 식별자의 입력이 다릅니다")

    def claim(self, owner: Tsid, lease_expires_at: datetime) -> "MeetingAnalysisRunDto":
        if self.status is not MeetingRunStatus.ACCEPTED:
            raise MeetingRunConflictError("접수 상태의 실행만 시작할 수 있습니다")
        return replace(
            self, status=MeetingRunStatus.RUNNING, claimed_by=owner, claimed_until=lease_expires_at
        )

    def is_claimed(self, now: datetime) -> bool:
        """살아 있는 소유자가 실행 중인지입니다."""
        return self.status is MeetingRunStatus.RUNNING and holds_claim(self.claimed_until, now)

    def reclaim_expired(self, now: datetime) -> "MeetingAnalysisRunDto | None":
        """담당 기한이 지난 실행을 넘겨받습니다.

        처음 끊긴 실행은 정해진 영역을 두고 남은 영역만 다시 돌리고, 두 번째로 끊긴 실행은 중단으로 닫습니다.
        """
        return take_expired(
            self, self._is_running, self.claimed_until, now, self._restart_or_interrupt
        )

    def interrupt_expired(self, now: datetime) -> "MeetingAnalysisRunDto | None":
        """담당 기한이 지난 실행을 중단으로 닫습니다."""
        return take_expired(
            self,
            self._is_running,
            self.claimed_until,
            now,
            lambda: self.interrupt(cast(Tsid, self.claimed_by)),
        )

    def renew_claim(self, owner: Tsid, until: datetime) -> "MeetingAnalysisRunDto":
        """소유자가 담당 기한을 늘립니다.

        기한이 지났어도 아직 자기 소유면 늘립니다. 자기가 종결한 실행은 그대로 둡니다.

        Raises:
            MeetingRunConflictError: 다른 소유자에게 넘어간 실행입니다.
        """
        self._require_owner(owner)
        if self.status is not MeetingRunStatus.RUNNING:
            return self
        return replace(self, claimed_until=until)

    def drop_claim(self, owner: Tsid, now: datetime) -> "MeetingAnalysisRunDto":
        """예외로 끝난 소유자가 담당을 놓습니다. 다음 수신이 만료를 기다리지 않고 넘겨받습니다."""
        self._require_owner(owner)
        if self.status is not MeetingRunStatus.RUNNING:
            return self
        return replace(self, claimed_until=now)

    def record_region(self, owner: Tsid, result: ArchivedRegionDto) -> "MeetingAnalysisRunDto":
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

    def interrupt(self, expected_owner: Tsid) -> "MeetingAnalysisRunDto":
        self._require_owner(expected_owner)
        if self.status is MeetingRunStatus.TERMINAL:
            return self
        if self.status is not MeetingRunStatus.RUNNING:
            raise MeetingRunConflictError("실행 중 기록만 중단으로 종결할 수 있습니다")
        existing = {item.region: item for item in self.results}
        results = tuple(
            existing[region]
            if region in existing
            else ArchivedRegionDto(
                region,
                None,
                None,
                RegionFailureDto(
                    "EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."
                ),
            )
            for region in AnalysisRegion
            if region in self.requested
        )
        return replace(self, status=MeetingRunStatus.TERMINAL, results=results)

    def restart(self, expected_owner: Tsid) -> "MeetingAnalysisRunDto":
        """끊긴 실행을 접수로 돌립니다. 정해진 영역은 남깁니다.

        Raises:
            MeetingRunConflictError: 소유자가 다르거나, 실행 중이 아니거나, 이미 한 번 다시 돌린 실행입니다.
        """
        self._require_owner(expected_owner)
        if self.status is not MeetingRunStatus.RUNNING or self.restarted:
            raise MeetingRunConflictError("끊긴 실행은 한 번만 다시 돌릴 수 있습니다")
        return replace(
            self,
            status=MeetingRunStatus.ACCEPTED,
            claimed_by=None,
            restarted=True,
            claimed_until=None,
        )

    def unclaim(self, expected_owner: Tsid) -> "MeetingAnalysisRunDto":
        """우리 종료로 끊긴 실행을 접수로 되돌립니다. 재시작 횟수는 쓰지 않고 정해진 영역은 남깁니다."""
        self._require_owner(expected_owner)
        if self.status is not MeetingRunStatus.RUNNING:
            raise MeetingRunConflictError("실행 중 기록만 접수로 되돌릴 수 있습니다")
        return replace(self, status=MeetingRunStatus.ACCEPTED, claimed_by=None, claimed_until=None)

    @property
    def _is_running(self) -> bool:
        return self.status is MeetingRunStatus.RUNNING

    def _restart_or_interrupt(self) -> "MeetingAnalysisRunDto":
        owner = cast(Tsid, self.claimed_by)
        return self.interrupt(owner) if self.restarted else self.restart(owner)

    def _require_owner(self, owner: Tsid) -> None:
        if self.claimed_by != owner:
            raise MeetingRunConflictError("실행 소유권이 다릅니다")

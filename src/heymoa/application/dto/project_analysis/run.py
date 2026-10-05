from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import cast

from heymoa.application.dto.project_analysis.job import ProjectFailureDto, ProjectPurpose
from heymoa.application.dto.run_claim import holds_claim, take_expired
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ArchivedProjectResultDto",
    "ProjectAnalysisRunDto",
    "ProjectRunStatus",
    "ProjectRunConflictError",
]


class ProjectRunConflictError(ValueError):
    """같은 요청의 입력이나 실행 소유권·상태가 충돌합니다."""


class ProjectRunStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    RUNNING = "RUNNING"
    TERMINAL = "TERMINAL"


@dataclass(frozen=True, slots=True)
class ArchivedProjectResultDto:
    version: Tsid | None
    body: bytes | None
    failure: ProjectFailureDto | None

    def __post_init__(self) -> None:
        if self.failure is None:
            if self.version is None or not self.body:
                raise ValueError("성공 보관에는 결과 버전과 본문이 필요합니다")
        elif self.version is not None or self.body is not None:
            raise ValueError("실패 보관에 성공 결과를 넣을 수 없습니다")


@dataclass(frozen=True, slots=True)
class ProjectAnalysisRunDto:
    request_id: Tsid
    run_id: Tsid
    input_version: str
    purpose: ProjectPurpose
    project_id: Tsid
    callback_url: str
    snapshot: bytes
    status: ProjectRunStatus
    claimed_by: Tsid | None
    result: ArchivedProjectResultDto | None
    restarted: bool = False
    """끊긴 실행을 한 번 처음부터 다시 돌렸는지입니다. 두 번째로 끊기면 중단으로 종결합니다."""
    claimed_until: datetime | None = None
    """실행 소유자가 이때까지만 실행을 가집니다. 갱신이 켜지면 소유자가 주기마다 늘리고, 꺼지면 시작 때
    한 번 적습니다. 지나면 소유자가 죽은 것으로 보고 끊긴 실행으로 넘겨받습니다."""

    def __post_init__(self) -> None:
        if not self.snapshot or not self.input_version.strip():
            raise ValueError("프로젝트 실행에는 고정 입력이 필요합니다")
        if self.status is ProjectRunStatus.ACCEPTED:
            if (
                self.claimed_by is not None
                or self.result is not None
                or self.claimed_until is not None
            ):
                raise ValueError("접수 실행에는 소유자나 결과, 담당이 없어야 합니다")
        elif self.claimed_by is None:
            raise ValueError("시작한 실행에는 소유자가 필요합니다")
        if (self.status is ProjectRunStatus.TERMINAL) != (self.result is not None):
            raise ValueError("종결 상태와 보관 결과가 일치해야 합니다")

    def require_snapshot(self, snapshot: bytes) -> None:
        if self.snapshot != snapshot:
            raise ProjectRunConflictError("동일 요청 식별자의 입력이 다릅니다")

    def claim(self, owner: Tsid, lease_expires_at: datetime) -> "ProjectAnalysisRunDto":
        if self.status is not ProjectRunStatus.ACCEPTED:
            raise ProjectRunConflictError("접수 실행만 시작할 수 있습니다")
        return replace(
            self, status=ProjectRunStatus.RUNNING, claimed_by=owner, claimed_until=lease_expires_at
        )

    def is_claimed(self, now: datetime) -> bool:
        """살아 있는 소유자가 실행 중인지입니다."""
        return self.status is ProjectRunStatus.RUNNING and holds_claim(self.claimed_until, now)

    def reclaim_expired(self, now: datetime) -> "ProjectAnalysisRunDto | None":
        """담당 기한이 지난 실행을 넘겨받습니다. 처음 끊긴 것은 처음부터 다시, 두 번째는 중단으로 닫습니다."""
        return take_expired(
            self,
            self.status is ProjectRunStatus.RUNNING,
            self.claimed_until,
            now,
            self._restart_or_interrupt,
        )

    def renew_claim(self, owner: Tsid, until: datetime) -> "ProjectAnalysisRunDto":
        """소유자가 담당 기한을 늘립니다. 이미 지났어도 아직 자기 소유면 늘립니다 — 넘겨받힌 뒤만 충돌입니다.

        자기가 종결한 실행은 그대로 둡니다. 결과를 보낸 뒤 갱신이 돌아도 소유권을 잃은 것이 아닙니다.
        """
        self._require_owner(owner)
        if self.status is not ProjectRunStatus.RUNNING:
            return self
        return replace(self, claimed_until=until)

    def drop_claim(self, owner: Tsid, now: datetime) -> "ProjectAnalysisRunDto":
        """예외로 끝난 소유자가 담당을 놓습니다. 다음 재요청이 만료를 기다리지 않고 닫습니다."""
        self._require_owner(owner)
        if self.status is not ProjectRunStatus.RUNNING:
            return self
        return replace(self, claimed_until=now)

    def record_result(
        self, owner: Tsid, result: ArchivedProjectResultDto
    ) -> "ProjectAnalysisRunDto":
        self._require_owner(owner)
        if self.result is not None:
            if self.result != result:
                raise ProjectRunConflictError("이미 보관한 결과는 변경할 수 없습니다")
            return self
        if self.status is not ProjectRunStatus.RUNNING:
            raise ProjectRunConflictError("실행 중 상태에서만 결과를 보관할 수 있습니다")
        return replace(self, status=ProjectRunStatus.TERMINAL, result=result)

    def interrupt(self, expected_owner: Tsid) -> "ProjectAnalysisRunDto":
        self._require_owner(expected_owner)
        if self.status is ProjectRunStatus.TERMINAL:
            return self
        return self.record_result(
            expected_owner,
            ArchivedProjectResultDto(
                None,
                None,
                ProjectFailureDto(
                    "EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."
                ),
            ),
        )

    def restart(self, expected_owner: Tsid) -> "ProjectAnalysisRunDto":
        """끊긴 실행을 접수로 돌립니다. 한 번뿐입니다."""
        self._require_owner(expected_owner)
        if self.status is not ProjectRunStatus.RUNNING or self.restarted:
            raise ProjectRunConflictError("끊긴 실행은 한 번만 다시 돌릴 수 있습니다")
        return replace(
            self,
            status=ProjectRunStatus.ACCEPTED,
            claimed_by=None,
            restarted=True,
            claimed_until=None,
        )

    def unclaim(self, expected_owner: Tsid) -> "ProjectAnalysisRunDto":
        """우리 종료로 끊긴 실행을 새 접수로 되돌립니다. 재시작 횟수는 쓰지 않습니다."""
        self._require_owner(expected_owner)
        if self.status is not ProjectRunStatus.RUNNING:
            raise ProjectRunConflictError("실행 중 기록만 접수로 되돌릴 수 있습니다")
        return replace(self, status=ProjectRunStatus.ACCEPTED, claimed_by=None, claimed_until=None)

    def _restart_or_interrupt(self) -> "ProjectAnalysisRunDto":
        # 실행 중이면 소유자가 있습니다(`__post_init__`).
        owner = cast(Tsid, self.claimed_by)
        return self.interrupt(owner) if self.restarted else self.restart(owner)

    def _require_owner(self, owner: Tsid) -> None:
        if self.claimed_by != owner:
            raise ProjectRunConflictError("실행 소유권이 다릅니다")

from dataclasses import dataclass, replace
from enum import StrEnum

from heymoa.application.dto.project_analysis.job import ProjectFailure, ProjectPurpose
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ArchivedProjectResult", "ProjectRun", "ProjectRunStatus", "ProjectRunConflictError"]


class ProjectRunConflictError(ValueError):
    """같은 요청의 입력이나 실행 소유권·상태가 충돌합니다."""


class ProjectRunStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    RUNNING = "RUNNING"
    TERMINAL = "TERMINAL"


@dataclass(frozen=True, slots=True)
class ArchivedProjectResult:
    version: Tsid | None
    body: bytes | None
    failure: ProjectFailure | None

    def __post_init__(self) -> None:
        if self.failure is None:
            if self.version is None or not self.body:
                raise ValueError("성공 보관에는 결과 버전과 본문이 필요합니다")
        elif self.version is not None or self.body is not None:
            raise ValueError("실패 보관에 성공 결과를 넣을 수 없습니다")


@dataclass(frozen=True, slots=True)
class ProjectRun:
    request_id: Tsid
    run_id: Tsid
    input_version: str
    purpose: ProjectPurpose
    project_id: Tsid
    note_id: Tsid | None
    callback_url: str
    previous_run_id: Tsid | None
    snapshot: bytes
    status: ProjectRunStatus
    owner: Tsid | None
    result: ArchivedProjectResult | None

    def __post_init__(self) -> None:
        if not self.snapshot or not self.input_version.strip():
            raise ValueError("프로젝트 실행에는 고정 입력이 필요합니다")
        if (self.purpose is ProjectPurpose.COMPARISON) != (self.note_id is not None):
            raise ValueError("프로젝트 비교 실행에만 회의가 필요합니다")
        if self.run_id == self.previous_run_id:
            raise ValueError("이전 실행과 새 실행은 달라야 합니다")
        if self.status is ProjectRunStatus.ACCEPTED:
            if self.owner is not None or self.result is not None:
                raise ValueError("접수 실행에는 소유자나 결과가 없어야 합니다")
        elif self.owner is None:
            raise ValueError("시작한 실행에는 소유자가 필요합니다")
        if (self.status is ProjectRunStatus.TERMINAL) != (self.result is not None):
            raise ValueError("종결 상태와 보관 결과가 일치해야 합니다")

    def require_snapshot(self, snapshot: bytes) -> None:
        if self.snapshot != snapshot:
            raise ProjectRunConflictError("동일 요청 식별자의 입력이 다릅니다")

    def require_previous(self, previous: "ProjectRun") -> None:
        if self.previous_run_id != previous.run_id:
            raise ProjectRunConflictError("이전 실행 식별자가 다릅니다")
        if (self.project_id, self.note_id, self.purpose) != (
            previous.project_id,
            previous.note_id,
            previous.purpose,
        ):
            raise ProjectRunConflictError("이전 실행의 프로젝트·회의·목적이 다릅니다")
        if previous.status is not ProjectRunStatus.TERMINAL:
            raise ProjectRunConflictError("이전 실행을 종결한 뒤 재생성해야 합니다")

    def start(self, owner: Tsid) -> "ProjectRun":
        if self.status is not ProjectRunStatus.ACCEPTED:
            raise ProjectRunConflictError("접수 실행만 시작할 수 있습니다")
        return replace(self, status=ProjectRunStatus.RUNNING, owner=owner)

    def record_result(self, owner: Tsid, result: ArchivedProjectResult) -> "ProjectRun":
        self._require_owner(owner)
        if self.result is not None:
            if self.result != result:
                raise ProjectRunConflictError("이미 보관한 결과는 변경할 수 없습니다")
            return self
        if self.status is not ProjectRunStatus.RUNNING:
            raise ProjectRunConflictError("실행 중 상태에서만 결과를 보관할 수 있습니다")
        return replace(self, status=ProjectRunStatus.TERMINAL, result=result)

    def interrupt(self, expected_owner: Tsid) -> "ProjectRun":
        self._require_owner(expected_owner)
        if self.status is ProjectRunStatus.TERMINAL:
            return self
        return self.record_result(
            expected_owner,
            ArchivedProjectResult(
                None,
                None,
                ProjectFailure(
                    "EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."
                ),
            ),
        )

    def _require_owner(self, owner: Tsid) -> None:
        if self.owner != owner:
            raise ProjectRunConflictError("실행 소유권이 다릅니다")

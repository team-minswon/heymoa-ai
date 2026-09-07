from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ArchivedRegion", "MeetingRun", "MeetingRunStatus"]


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
    previous_run_id: Tsid | None
    snapshot: bytes
    status: MeetingRunStatus
    owner: Tsid | None
    results: tuple[ArchivedRegion, ...]

    def __post_init__(self) -> None:
        regions = {item.region for item in self.results}
        if len(regions) != len(self.results) or not regions <= self.requested:
            raise ValueError("보관 영역이 중복되거나 요청 범위를 벗어났습니다")
        if not self.requested or not self.snapshot or not self.input_version.strip():
            raise ValueError("실행의 고정 입력과 요청 영역이 필요합니다")
        if self.status is MeetingRunStatus.TERMINAL and regions != self.requested:
            raise ValueError("종결 실행에 요청 영역의 보관 결과가 없습니다")
        if self.status is MeetingRunStatus.ACCEPTED and (self.owner is not None or self.results):
            raise ValueError("접수 실행에는 실행 소유자나 결과가 없어야 합니다")
        if self.status is MeetingRunStatus.RUNNING and self.owner is None:
            raise ValueError("실행 중 기록에는 소유자가 필요합니다")

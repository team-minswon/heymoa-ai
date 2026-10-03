from collections.abc import AsyncGenerator, Sequence
from typing import Protocol

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import (
    MeetingAnalysisJobDto,
    MeetingAnalysisRequestDto,
)
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelationsDto
from heymoa.application.dto.meeting_analysis.relations_drafts import RelationsDraftsDto
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDraftsDto,
    MeetingRelationDto,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "AgendaSummarizer",
    "MeetingAnalysisRequests",
    "MeetingProgressReader",
    "MeetingGenerator",
    "MeetingReadiness",
    "MeetingRegionGeneration",
    "MeetingResultNotifier",
    "ProjectRelationGenerator",
    "ProjectRelationTargets",
    "RelationRefiner",
    "RelationsDraftsGenerator",
    "TargetCollectionObserver",
]


class MeetingAnalysisRequests(Protocol):
    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequestDto | None:
        """큐 메시지에는 요청 ID 만 있어 본문을 server 에 되묻습니다.
        요청이나 노트가 지워졌으면 None 이고, 다른 실패는 전파합니다."""
        ...


class MeetingProgressReader(Protocol):
    """회의 진행과 전체 시도 이력을 같은 읽기로 제공합니다. 조회 오류는 전파합니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
        """terminal·실패 이력을 포함하며, 저장된 진행이 없는 경우와 조회 실패를 구분합니다."""
        ...


class MeetingReadiness(Protocol):
    async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        """준비 실패를 반환합니다. None은 준비 완료이며 취소는 전파합니다."""
        ...


class ProjectRelationGenerator(Protocol):
    async def generate_project_relations(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> ProjectRelationDraftsDto:
        """이번 회의 명제와 도착 항목의 관계·할 일 변경을 라벨·번호 그대로의 초안으로 받습니다.
        해석·선별은 호출자가 합니다. 파싱·호출 실패와 취소는 전파합니다."""
        ...


class MeetingGenerator(ProjectRelationGenerator, Protocol):
    async def generate_evaluation(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> EvaluationDraftsDto:
        """평가 영역의 출력을 라벨 그대로의 초안으로 받습니다. 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        """할 일마다 담당·기한을 번호 그대로의 초안으로 받습니다. 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...


class RelationRefiner(Protocol):
    async def refine_relations(self, inputs: MeetingInputDto, run_id: Tsid) -> RefinedRelationsDto:
        """실시간 원장의 초안을 이어받아 덩어리마다 다듬고 부모가 하나인 나무로 모읍니다.

        원장을 못 읽거나 호출 하나가 실패해도 결과를 냅니다. 그 사실은 보고에 남습니다. 최악은 초안 그대로이고,
        초안이 없으면 관계 없음입니다. 취소는 전파합니다.
        """
        ...


class RelationsDraftsGenerator(Protocol):
    async def generate_drafts(self, job: MeetingAnalysisJobDto) -> RelationsDraftsDto:
        """관계 다듬기·담당·기한·프로젝트 대비를 함께 돌립니다. 셋은 서로의 결과를 읽지 않습니다.

        담당·기한과 프로젝트 대비의 실패는 빈 초안으로 줄입니다. 다듬기 실패와 취소는 전파합니다.
        """
        ...


class AgendaSummarizer(Protocol):
    async def summarize_agendas(
        self, inputs: MeetingInputDto, relations: Sequence[MeetingRelationDto], run_id: Tsid
    ) -> AgendaSummaryDto:
        """회의를 안건 경계로 나눠 해석하고 결정을 종합한 요약을 만듭니다.

        호출 단위 하나의 실패·시간 초과는 그 단위의 대체 결과로 채우고 사유를 결과에 남깁니다. 조립이
        불변식에 걸린 것과 취소는 전파합니다.

        Args:
            relations: 같은 run 의 RELATIONS 결과입니다. 관계 해석을 끄면 비웁니다.
        """
        ...


class ProjectRelationTargets(Protocol):
    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        """이번 회의 명제가 견줄 프로젝트 항목을 서버의 현재 승인 버전에서 모읍니다.

        요청 승인 버전은 색인을 다시 읽을지의 신호입니다. 현재 명제가 없으면 아무것도 읽지 않습니다.

        Raises:
            KnowledgeReadError: 읽지 못할 때. 다시 모으는 상한을 넘어서도 버전이 바뀌면 CONFLICT 입니다.
        """
        ...


class TargetCollectionObserver(Protocol):
    def report_collection(self, report: TargetCollectionReportDto) -> None:
        """도착 항목을 모은 한 번의 결과를 받습니다. 관측이 실패해도 예외를 올리지 않습니다."""
        ...


class MeetingRegionGeneration(Protocol):
    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
        """모델 호출 전 준비를 봅니다. 준비가 따라올 때까지 기다리므로 호출자는 실행 소유권 밖에서
        부릅니다. None 은 준비 완료이고 취소는 전파합니다."""
        ...

    def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]]:
        """요청 영역을 한 번씩 반환합니다. 다음 생성 전 호출자가 보관하며 취소는 전파합니다.
        `failure` 가 있으면 모델을 부르지 않고 요청 영역 전부를 그 실패로 닫습니다."""
        ...


class MeetingResultNotifier(Protocol):
    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        """보관된 종결 결과만 전달합니다. 전달 실패는 전파하며 결과를 다시 생성하지 않습니다."""
        ...

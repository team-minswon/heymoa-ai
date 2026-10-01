from collections.abc import AsyncGenerator
from typing import Protocol

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraft,
    AgendaReadingDraft,
    AgendaReadingInput,
    DecisionSynthesisDraft,
    DecisionSynthesisInput,
)
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraft, AssignmentInput
from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob, MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDrafts,
    ProjectRelationInput,
)
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReport
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionResult,
    RegionSuccess,
    RelationDrafts,
)
from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.dto.meeting_analysis.summary import SummaryDrafts, SummaryInput
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "AgendaSummaryGenerator",
    "MeetingAnalysisRequests",
    "MeetingAnalysisProgress",
    "MeetingGenerator",
    "MeetingReadiness",
    "MeetingRegionGeneration",
    "MeetingResultNotifier",
    "ProjectRelationGenerator",
    "ProjectRelationTargets",
    "TargetCollectionObserver",
]


class MeetingAnalysisRequests(Protocol):
    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequest | None:
        """큐 메시지에는 요청 ID 만 있어 본문을 server 에 되묻습니다.
        요청이나 노트가 지워졌으면 None 이고, 다른 실패는 전파합니다."""
        ...


class MeetingAnalysisProgress(Protocol):
    """회의 진행과 전체 시도 이력을 같은 읽기로 제공합니다. 조회 오류는 전파합니다."""

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        """terminal·실패 이력을 포함하며, 저장된 진행이 없는 경우와 조회 실패를 구분합니다."""
        ...


class MeetingReadiness(Protocol):
    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        """준비 실패를 반환합니다. None은 준비 완료이며 취소는 전파합니다."""
        ...


class ProjectRelationGenerator(Protocol):
    async def generate_project_relations(
        self, inputs: ProjectRelationInput, run_id: Tsid
    ) -> ProjectRelationDrafts:
        """이번 회의 명제와 도착 항목의 관계·할 일 변경을 라벨·번호 그대로의 초안으로 받습니다.
        해석·선별은 호출자가 합니다. 파싱·호출 실패와 취소는 전파합니다."""
        ...


class MeetingGenerator(ProjectRelationGenerator, Protocol):
    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        """관계·평가 영역의 출력을 파싱합니다. 관계는 라벨 그대로의 초안이고 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def generate_assignments(
        self, inputs: AssignmentInput, run_id: Tsid
    ) -> tuple[AssignmentDraft, ...]:
        """할 일마다 담당·기한을 번호 그대로의 초안으로 받습니다. 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def generate_summary(
        self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
    ) -> SummaryDrafts:
        """클러스터 골격 위의 서술을 라벨·번호 그대로의 초안으로 받습니다. 해석·검증은 호출자가 합니다.

        Args:
            correction: 앞 출력이 걸린 검증 규칙 문장입니다. 주면 같은 입력 뒤에 교정 지시로 붙입니다.
        """
        ...


class AgendaSummaryGenerator(Protocol):
    """안건 경계로 나눈 요약의 모델 호출 셋입니다. 출력은 번호 그대로의 초안이고, 번호를 명제로
    되돌리고 범위를 검사하는 것은 호출자가 합니다. 사용자에게 보이는 글에 새어 나온 명제 번호는
    지워서 돌려줍니다. 시간 상한은 호출자가 두며, 파싱·호출 실패와 취소는 전파합니다."""

    async def segment_agendas(
        self, proposals: tuple[MeetingProposal, ...], run_id: Tsid
    ) -> tuple[AgendaDraft, ...]:
        """발화 순으로 늘어놓은 명제에서 안건이 시작하는 번호와 안건 제목을 받습니다."""
        ...

    async def read_agenda(self, inputs: AgendaReadingInput, run_id: Tsid) -> AgendaReadingDraft:
        """처리 단위 하나를 읽고 제목·설명·결론·남은 것을 받습니다."""
        ...

    async def synthesize_decisions(
        self, inputs: DecisionSynthesisInput, run_id: Tsid
    ) -> DecisionSynthesisDraft:
        """도입 후보에서 회의 제목 한 줄과 최종 결정 목록을 받습니다. 목록은 정책 상한 이하입니다."""
        ...


class ProjectRelationTargets(Protocol):
    async def collect_targets(
        self, reader: KnowledgeReader, inputs: MeetingInput
    ) -> ProjectRelationInput:
        """이번 회의 명제가 견줄 프로젝트 항목을 서버의 현재 승인 버전에서 모읍니다.

        요청 승인 버전은 색인을 다시 읽을지의 신호입니다. 현재 명제가 없으면 아무것도 읽지 않습니다.

        Raises:
            KnowledgeReadError: 읽지 못할 때. 다시 모으는 상한을 넘어서도 버전이 바뀌면 CONFLICT 입니다.
        """
        ...


class TargetCollectionObserver(Protocol):
    def report_collection(self, report: TargetCollectionReport) -> None:
        """도착 항목을 모은 한 번의 결과를 받습니다. 관측이 실패해도 예외를 올리지 않습니다."""
        ...


class MeetingRegionGeneration(Protocol):
    async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
        """모델 호출 전 준비를 봅니다. 준비가 따라올 때까지 기다리므로 호출자는 실행 소유권 밖에서
        부릅니다. None 은 준비 완료이고 취소는 전파합니다."""
        ...

    def generate_regions(
        self, job: MeetingAnalysisJob, failure: RegionFailure | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
        """요청 영역을 한 번씩 반환합니다. 다음 생성 전 호출자가 보관하며 취소는 전파합니다.
        `failure` 가 있으면 모델을 부르지 않고 요청 영역 전부를 그 실패로 닫습니다."""
        ...


class MeetingResultNotifier(Protocol):
    async def notify(self, run: MeetingRun, target: CallbackTarget) -> None:
        """보관된 종결 결과만 전달합니다. 전달 실패는 전파하며 결과를 다시 생성하지 않습니다."""
        ...

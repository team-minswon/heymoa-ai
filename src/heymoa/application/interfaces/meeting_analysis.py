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
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkDto,
    AgendaLinkInputDto,
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationCallResultDto,
    RelationPairsDto,
)
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, SettledAgendas
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "AgendaSummarizer",
    "AssignmentGenerator",
    "MeetingAnalysisRequests",
    "MeetingLinkJudge",
    "MeetingLinker",
    "MeetingProgressReader",
    "MeetingReadiness",
    "MeetingRegionGeneration",
    "MeetingResultNotifier",
    "ProjectRelationGenerator",
    "ProjectRelationTargets",
    "TargetCollectionObserver",
    "TextEmbedder",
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


class MeetingLinkJudge(Protocol):
    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        """같은 회의의 쌍마다 조건 질문의 답을 받습니다. 파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def propose_links(
        self, inputs: LinkCandidateInputDto, run_id: Tsid
    ) -> tuple[LinkHypothesisDraftDto, ...]:
        """후보 단계 호출 하나입니다. 명제마다 앞선 항목과의 관계 가설을 번호 그대로 받습니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def verify_links(
        self, inputs: LinkVerifyInputDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        """검증 단계 호출 하나입니다. 가설마다 조건 질문의 답을 받습니다. 파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def link_agendas(
        self, inputs: AgendaLinkInputDto, run_id: Tsid
    ) -> tuple[AgendaLinkDraftDto, ...]:
        """안건 이어짐 호출 하나입니다. 이번 안건마다 후보 앞선 안건의 이어짐 여부를 받습니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...


class MeetingLinker(Protocol):
    async def analyze_projects(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        """승격 후보의 관계와 호출 결과입니다. 정상 빈 판정·검증 실패를 구분하고 취소는 전파합니다."""
        ...

    async def analyze_meetings(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        """같은·이전 회의의 관계와 호출 결과입니다. 단위 실패는 격리하고 취소는 전파합니다."""
        ...

    async def link_agendas(
        self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
    ) -> tuple[AgendaLinkDto, ...]:
        """이번 안건 → 앞선 노트 안건의 이어짐입니다. 임베딩이나 호출이 실패하면 그만큼 빠지고, 취소는 전파합니다."""
        ...


class TextEmbedder(Protocol):
    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        """글마다 벡터 하나를 같은 순서로 돌려줍니다. 실패는 전파합니다."""
        ...


class AssignmentGenerator(Protocol):
    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        """할 일마다 담당·기한을 번호 그대로의 초안으로 받습니다. 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...


class AgendaSummarizer(Protocol):
    async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
        """회의 뒤 안건 확정입니다. 확정이 실패하면 물러선 안건과 사유를 돌려주고, 안건 행을 못 읽으면 전파합니다."""
        ...

    async def load_agendas(self, inputs: MeetingInputDto) -> SettledAgendas:
        """저장된 안건 행을 확정 없이 읽습니다. 못 읽으면 전파합니다."""
        ...

    async def summarize_agendas(
        self, inputs: MeetingInputDto, run_id: Tsid, settled: SettledAgendas | None = None
    ) -> AgendaSummaryDto:
        """회의를 안건 경계로 나눠 해석하고 결정을 종합한 요약을 만듭니다. 확정 결과를 안 주면 스스로 확정합니다.

        호출 단위 하나의 실패·시간 초과는 그 단위의 대체 결과로 채우고 사유를 결과에 남깁니다. 조립이
        불변식에 걸린 것과 취소는 전파합니다.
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
        `failure` 가 있으면 모델을 부르지 않고 요청 영역 전부를 그 실패로 닫습니다. 더 만들지 않는
        영역(EVALUATION)은 모델 없이 퇴역 사유(`EVALUATION_RETIRED`)로 닫습니다."""
        ...


class MeetingResultNotifier(Protocol):
    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        """보관된 종결 결과를 요청 영역 전부로 전달합니다(TERMINAL). 전달 실패는 전파하며 결과를 다시
        생성하지 않습니다. server 가 정해진 영역과 다르다고(불변 보장 위반) 받지 않으면 관측만 남깁니다."""
        ...

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        """실행 중에 지금까지 정해진 영역만 전달합니다(RUNNING). 한 번만 보내고 다시 보내지 않으며 실패는
        전파합니다. 정해진 영역이 없으면 `ValueError` 입니다."""
        ...

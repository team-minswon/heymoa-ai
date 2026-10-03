"""프로젝트 지식 색인입니다. 회의 분석의 프로젝트 대비가 후보를 고르고 도착 항목을 읽을 때 씁니다.

색인 한 곳의 약속이라 한 파일에 둡니다.
"""

from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ScoreFloorDto",
    "EligibleScoresDto",
    "KnowledgeScoreDto",
    "ProjectIndexCatchUp",
    "ProjectKnowledgeRepository",
]


@dataclass(frozen=True, slots=True)
class KnowledgeScoreDto:
    """질의 하나에 대해 항목 하나를 잰 값입니다. 임베딩이 아직 없으면 의미 축이 없습니다."""

    reference: ApprovedReferenceDto
    surface: float
    semantic: float | None


@dataclass(frozen=True, slots=True)
class ScoreFloorDto:
    """어느 축으로든 이 값 이상이어야 후보 순위에 오릅니다. 의미 축이 없는 항목은 표면 축으로만 봅니다."""

    surface: float
    semantic: float


@dataclass(frozen=True, slots=True)
class EligibleScoresDto:
    """문턱을 넘은 축만 질의 순서로 담습니다. `pairs` 는 잰 쌍 전체의 수로, 넘은 비율의 분모입니다."""

    per_query: tuple[tuple[KnowledgeScoreDto, ...], ...]
    pairs: int


class ProjectKnowledgeRepository(Protocol):
    """저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다."""

    async def find_version(self, project_id: Tsid) -> int | None:
        """색인이 따라잡은 승인 버전입니다. 한 번도 따라잡지 않았거나 교체 중이면 None 입니다."""
        ...

    async def replace_all(
        self, project_id: Tsid, approval_version: int, items: tuple[ApprovedItemDto, ...]
    ) -> None:
        """그 승인 버전의 현재 항목 전체로 바꿉니다.

        없어진 항목은 지우고 revision 이 바뀐 항목만 임베딩을 새로 삽니다. 임베딩을 다 채운 뒤에만
        승인 버전을 기록하므로, 도중에 실패하면 다음 따라잡기가 다시 합니다. 같은 프로젝트의 행 교체는
        한 번에 하나이고, 끝나기 전에 다른 교체가 시작되면 앞 교체는 승인 버전을 기록하지 않습니다.
        이미 더 새 승인 버전이 행을 바꿨으면 아무것도 하지 않습니다.

        Raises:
            ValueError: 임베딩 제공자가 본문 수와 다른 수의 벡터를 돌려줬을 때. 임베딩 호출 실패도 전파합니다.
        """
        ...

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        """색인에 있는 그 항목들을 참조 순서로 읽습니다. 없거나 revision 이 다른 참조는 빠집니다."""
        ...

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        """질의마다 그 프로젝트 항목 전체의 표면형·의미 축을 잽니다.

        결과는 질의 순서이고 한 질의 안은 항목 id 순입니다. 임베딩 호출 실패는 전파합니다.
        """
        ...

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        """회의 명제마다 `measure_axes` 와 같은 값을 재되 `floor` 를 넘은 축만 돌려줍니다.

        명제의 임베딩은 같은 명제(id·revision·문장)의 저장본이 있으면 다시 사지 않습니다.

        문턱 아래 쌍을 색인 밖으로 꺼내지 않으려는 것입니다. 결과 순서와 실패 전파는 `measure_axes` 와 같습니다.
        """
        ...


class ProjectIndexCatchUp(Protocol):
    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int | None
    ) -> int:
        """색인을 서버의 현재 승인 버전으로 맞추고 그 버전을 돌려줍니다.

        `expected_version` 은 요청이 알려 준 버전입니다. 색인이 이미 그 버전이면 서버를 읽지 않습니다.
        아니면 목록 첫 페이지를 버전 없이 읽어 서버의 현재 버전을 알고, 나머지 페이지는 그 버전으로 고정해
        읽습니다. 색인이 이미 그 현재 버전이면 바꾸지 않습니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못할 때. 이어 읽는 사이 다른 확정이 버전을 올리면 CONFLICT 입니다.
        """
        ...

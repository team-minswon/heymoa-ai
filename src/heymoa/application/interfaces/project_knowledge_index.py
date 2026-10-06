"""프로젝트 지식 색인입니다. 회의 분석의 프로젝트 대비가 후보를 고르고 도착 항목을 읽을 때 씁니다.

색인과 그 색인을 따라잡는 데 필요한 약속이라 한 파일에 둡니다.
"""

from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ScoreFloorDto",
    "EligibleScoresDto",
    "KnowledgeChanges",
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
        """색인이 따라잡은 승인 버전입니다. 한 번도 따라잡지 않았으면 None 입니다."""
        ...

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        """그 승인 버전의 변경분 한 쪽을 씁니다. 바뀐 항목을 덮어쓰고 끝난 항목을 지운 뒤 빈 임베딩을 채웁니다.

        다른 따라잡기가 더 새 승인 버전의 쪽을 이미 쓰기 시작했으면 아무것도 쓰지 않고 거짓입니다 — 늦게 온
        옛 쪽이 새 쪽이 지운 항목을 되살리지 못하게 합니다. 쓰기 시작한 판 표시와 쪽 쓰기는 한 트랜잭션입니다.
        같은 판 안에서 한 항목은 저장된 것과 revision 이 같거나 큰 쪽만 씁니다. revision 이 바뀐 항목만
        임베딩을 새로 삽니다.

        Raises:
            ValueError: 임베딩 제공자가 본문 수와 다른 수의 벡터를 돌려줬을 때. 임베딩 호출 실패도 전파합니다.
        """
        ...

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        """색인이 그 승인 버전까지 따라잡았다고 적습니다. 적힌 것보다 클 때만 바꿉니다."""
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


class KnowledgeChanges(Protocol):
    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        """`query.since` 승인 버전 뒤로 바뀐 항목과 끝난 항목을 한 쪽 읽습니다.

        그보다 옛 승인 버전을 주면 서버는 현재 항목 전체를 돌려줍니다. 커서는 첫 쪽의 승인 버전을 고정합니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못하거나 응답이 계약과 다를 때. 이어 읽는 사이 승인 버전이
                오르면 CONFLICT 입니다.
        """
        ...


class ProjectIndexCatchUp(Protocol):
    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int | None
    ) -> None:
        """색인을 서버의 현재 승인 버전으로 따라잡습니다.

        `expected_version` 은 요청이 알려 준 버전입니다. 색인이 이미 그 버전 이상이면 서버를 읽지 않습니다.
        아니면 색인 버전 뒤로 바뀐 것만 읽어 덮어쓰고, 다 쓴 뒤에 마지막 쪽의 승인 버전을 기록합니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못할 때. 그때는 승인 버전을 올리지 않습니다. 이어 읽는 사이의
                판 충돌이 상한만큼 이어지면 UNAVAILABLE 입니다.
        """
        ...

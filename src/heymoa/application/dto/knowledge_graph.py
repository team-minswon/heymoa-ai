from collections.abc import Hashable, Iterable
from dataclasses import dataclass

from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE, require_approval_version
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection, TraversalOutcome

__all__ = [
    "MAX_FRONTIER",
    "FrontierExpansionDto",
    "FrontierReadDto",
    "GraphTraversalDto",
    "TraversalResultDto",
]

# 관계 확장 한 번에 서버가 받는 frontier 항목 수 상한입니다(서버 application.yml `max-frontier`).
MAX_FRONTIER = 20


@dataclass(frozen=True, slots=True)
class GraphTraversalDto:
    """시작 항목에서 승인된 관계를 여러 단계 읽어 달라는 요청입니다.

    `approval_version` 이 있으면 모든 단계를 그 버전으로 읽고, 다른 버전이 오면 충돌입니다. None 이면
    고정하지 않고 읽을 때마다의 현재를 읽습니다.
    """

    project_id: Tsid
    approval_version: int | None
    start: tuple[ApprovedReferenceDto, ...]
    direction: TraversalDirection
    depth: int

    def __post_init__(self) -> None:
        if self.approval_version is not None:
            require_approval_version(self.approval_version)
        _require_frontier(self.start)
        if self.depth < 1:
            raise ValueError("탐색 깊이는 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class FrontierReadDto:
    """frontier 항목 묶음의 직접 관계와 양 끝점을 한 번에 읽는 요청입니다.

    `limit` 은 이 읽기가 받을 관계 상한입니다. 이어 읽기 커서는 없습니다 — 넘치면 서버가
    잘라 알리고(`FrontierExpansionDto.truncated`) 부르는 쪽이 frontier 를 줄여 다시 읽습니다.
    """

    project_id: Tsid
    approval_version: int | None
    """None 이면 서버의 현재 버전을 읽습니다."""
    frontier: tuple[ApprovedReferenceDto, ...]
    direction: TraversalDirection
    limit: int

    def __post_init__(self) -> None:
        if self.approval_version is not None:
            require_approval_version(self.approval_version)
        _require_frontier(self.frontier)
        if not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValueError("한 번 읽기 관계 상한은 1~100이어야 합니다")
        if len(self.frontier) > MAX_FRONTIER:
            raise ValueError("한 번 읽기 frontier 는 서버 상한 이하여야 합니다")


@dataclass(frozen=True, slots=True)
class FrontierExpansionDto:
    """읽은 승인 버전과 관계, 그 관계들의 양 끝점 항목입니다.

    `truncated` 면 상한에 잘린 앞부분입니다. 이어 읽을 커서는 없고, 부르는 쪽이 frontier 를
    줄여 다시 읽습니다. 끝점은 관계에서만 옵니다. 관계 없이 온 항목은 어디서 왔는지 알 수 없어
    값이 거절합니다 — 받아 두면 예산을 쓰며 한 단계 더 읽힙니다.
    """

    approval_version: int
    relations: tuple[ApprovedRelationDto, ...]
    endpoints: tuple[ApprovedItemDto, ...]
    truncated: bool = False

    def __post_init__(self) -> None:
        require_approval_version(self.approval_version)
        _require_graph(self.relations, self.endpoints)


@dataclass(frozen=True, slots=True)
class TraversalResultDto:
    """읽은 항목과 원래 방향의 관계 집합입니다. 경로는 여기서 실제 관계로 복원합니다.

    `reads`·`depth`·`widest_frontier`·`chunks` 는 답변에 쓰이지 않고 관측이 그립니다 — 어느
    상한에 잘렸는지는 `outcome` 이, 얼마나 읽고 멈췄는지는 이 넷이 말합니다. `depth` 는 읽기
    시작한 단계 수라 조각 중간에 멈춘 단계도 셉니다. `widest_frontier` 는 한 단계 frontier 의
    최대 항목 수, `chunks` 는 그 단계들을 서버 상한으로 나눈 조각 수입니다 — 잘려서 다시 읽은
    것은 `reads` 에만 셉니다.
    """

    approval_version: int | None
    """요청한 승인 버전입니다. 고정하지 않은 탐색은 단계마다 버전이 다를 수 있어 None 입니다."""
    outcome: TraversalOutcome
    items: tuple[ApprovedItemDto, ...]
    relations: tuple[ApprovedRelationDto, ...]
    unread: tuple[ApprovedReferenceDto, ...]
    reads: int
    depth: int
    widest_frontier: int
    chunks: int

    def __post_init__(self) -> None:
        if self.approval_version is not None:
            require_approval_version(self.approval_version)
        _require_graph(self.relations, self.items)
        _require_unique(self.unread, "읽지 못한 frontier")
        if self.outcome.is_partial != bool(self.unread):
            raise ValueError("부분 결과에만 읽지 못한 frontier 가 남습니다")
        if self.outcome is TraversalOutcome.NO_RELATIONS and self.relations:
            raise ValueError("관계가 있으면 빈 관계로 끝난 것이 아닙니다")
        if min(self.reads, self.depth, self.widest_frontier, self.chunks) < 0:
            raise ValueError("조회 횟수·도달 깊이·frontier 크기·조각 수는 음수일 수 없습니다")


def _require_frontier(frontier: tuple[ApprovedReferenceDto, ...]) -> None:
    if not frontier:
        raise ValueError("읽을 항목이 하나도 없습니다")
    _require_unique(frontier, "읽을 항목")


def _require_graph(
    relations: tuple[ApprovedRelationDto, ...], items: tuple[ApprovedItemDto, ...]
) -> None:
    _require_unique((relation.id for relation in relations), "관계 ID")
    references = {item.reference for item in items}
    if len(references) != len(items):
        raise ValueError("항목 ID/revision 이 중복되었습니다")
    touched = {end for relation in relations for end in (relation.source, relation.target)}
    if not touched <= references:
        raise ValueError("관계의 끝점이 항목 집합에 없습니다")
    if touched != references:
        raise ValueError("관계가 가리키지 않는 항목이 섞였습니다")


def _require_unique(values: Iterable[Hashable], what: str) -> None:
    listed = list(values)
    if len(listed) != len(set(listed)):
        raise ValueError(f"{what}이 중복되었습니다")

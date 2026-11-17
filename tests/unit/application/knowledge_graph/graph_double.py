"""메모리 승인 그래프와 값 빌더입니다. 서버 일괄 확장 조회를 흉내 내되 판정은 하지 않습니다."""

from dataclasses import dataclass, field

from heymoa.application.dto.knowledge_graph import FrontierExpansionDto, FrontierReadDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

PROJECT = Tsid(100)
VERSION = 4
READER = KnowledgeReaderDto(Tsid(200), Tsid(201))


def item(id: int, revision: int = 1, content: str = "내용") -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(id), revision),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def relation(id: int, source: ApprovedItemDto, target: ApprovedItemDto) -> ApprovedRelationDto:
    return ApprovedRelationDto(
        Tsid(id), source.reference, target.reference, "CAUSED_BY", "배경", 1, "이유", ()
    )


def policy(**overrides: int | float) -> KnowledgeGraphPolicy:
    values: dict[str, int | float] = {
        "max_depth": 5,
        "max_items": 50,
        "max_relations": 100,
        "max_reads": 20,
        "page_limit": 50,
        "max_frontier": 20,
        "max_evidence_characters": 8000,
        "timeout_seconds": 10.0,
    }
    return KnowledgeGraphPolicy(**{**values, **overrides})


@dataclass
class FakeKnowledgeGraph:
    items: tuple[ApprovedItemDto, ...]
    relations: tuple[ApprovedRelationDto, ...]
    approval_version: int = VERSION
    queries: list[FrontierReadDto] = field(default_factory=list)
    version_after_reads: int | None = None
    """이만큼 읽은 뒤 승인 버전이 바뀝니다. 페이지 사이의 승인 버전 변경 사례입니다."""
    max_frontier: int | None = None
    rejected: frozenset[ApprovedReferenceDto] = frozenset()
    """이 항목이 든 조각은 형식 오류처럼 거절합니다."""
    """서버 설정의 frontier 상한입니다. 넘으면 서버처럼 400 `BAD_REQUEST` 로 거절합니다."""

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto:
        self.queries.append(query)
        if self.max_frontier is not None and len(query.frontier) > self.max_frontier:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_REQUEST)
        if self.rejected & set(query.frontier):
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_REQUEST)
        if query.project_id != PROJECT:
            raise KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED)
        known = {entry.reference for entry in self.items}
        if not set(query.frontier) <= known:
            raise KnowledgeReadError(KnowledgeReadFailure.NOT_FOUND)
        if self.version_after_reads is not None and len(self.queries) > self.version_after_reads:
            self.approval_version += 1
        frontier = set(query.frontier)
        matched = [
            rel
            for rel in self.relations
            if query.direction.accepts_endpoints(
                source_in_frontier=rel.source in frontier, target_in_frontier=rel.target in frontier
            )
        ]
        # 이어 읽기 커서가 없습니다. 상한을 넘으면 앞부분만 주고 잘렸다고 알립니다.
        page = matched[: query.limit]
        endpoints = {rel.source for rel in page} | {rel.target for rel in page}
        return FrontierExpansionDto(
            self.approval_version,
            tuple(page),
            tuple(entry for entry in self.items if entry.reference in endpoints),
            len(matched) > query.limit,
        )

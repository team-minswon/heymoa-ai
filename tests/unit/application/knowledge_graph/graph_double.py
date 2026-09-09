"""메모리 승인 그래프와 값 빌더입니다. 서버 일괄 확장 조회를 흉내 내되 판정은 하지 않습니다."""

from dataclasses import dataclass, field

from heymoa.application.dto.knowledge_graph import FrontierExpansion, FrontierRead
from heymoa.application.dto.project_analysis.input import (
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.domain.value_objects.proposal import ProposalKind

PROJECT = Tsid(100)
VERSION = 4
READER = KnowledgeReader(Tsid(200), Tsid(201))


def item(id: int, revision: int = 1, content: str = "내용") -> ApprovedItem:
    return ApprovedItem(
        ApprovedReference(Tsid(id), revision),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def relation(id: int, source: ApprovedItem, target: ApprovedItem) -> ApprovedRelation:
    return ApprovedRelation(
        Tsid(id), source.reference, target.reference, "CAUSED_BY", "배경", 1, "이유", ()
    )


def policy(**overrides: int | float) -> KnowledgeGraphPolicy:
    values: dict[str, int | float] = {
        "max_depth": 5,
        "max_items": 50,
        "max_relations": 100,
        "max_reads": 20,
        "page_limit": 50,
        "max_evidence_characters": 8000,
        "timeout_seconds": 10.0,
    }
    return KnowledgeGraphPolicy(**{**values, **overrides})


@dataclass
class FakeKnowledgeGraph:
    items: tuple[ApprovedItem, ...]
    relations: tuple[ApprovedRelation, ...]
    approval_version: int = VERSION
    queries: list[FrontierRead] = field(default_factory=list)
    version_after_reads: int | None = None
    """이만큼 읽은 뒤 승인 버전이 바뀝니다. 페이지 사이의 승인 버전 변경 사례입니다."""

    async def expand_frontier(
        self, reader: KnowledgeReader, query: FrontierRead
    ) -> FrontierExpansion:
        self.queries.append(query)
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
        start = 0
        if query.page.after is not None:
            start = next(i for i, rel in enumerate(matched) if rel.id == query.page.after) + 1
        page = matched[start : start + query.page.limit]
        after = page[-1].id if start + query.page.limit < len(matched) else None
        endpoints = {rel.source for rel in page} | {rel.target for rel in page}
        return FrontierExpansion(
            self.approval_version,
            tuple(page),
            tuple(entry for entry in self.items if entry.reference in endpoints),
            after,
        )

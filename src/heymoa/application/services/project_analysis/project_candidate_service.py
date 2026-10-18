"""프로젝트 대비 판정의 도착 항목을 모읍니다. 색인을 따라잡고, 출발 명제를 좁혀 두 축 순위로 후보를 고른
뒤 저장된 관계로 넓힙니다."""

import asyncio
import math
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Literal

from heymoa.application.dto.knowledge_graph import GraphTraversalDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto, KnowledgeReadError
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.application.interfaces.meeting_analysis import TargetCollectionObserver
from heymoa.application.interfaces.project_knowledge_index import (
    KnowledgeScoreDto,
    ProjectIndexCatchUp,
    ProjectKnowledgeRepository,
    ScoreFloorDto,
)
from heymoa.application.policies.meeting_analysis import ProjectCandidatePolicy
from heymoa.application.services.rank_fusion import fused_score, ranks_of
from heymoa.application.services.task_groups import unwrap_error
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.domain.value_objects.project_relation import SOURCE_KINDS
from heymoa.domain.value_objects.task import TaskStatus

__all__ = ["ProjectCandidateService"]


class ProjectCandidateService:
    def __init__(
        self,
        sync: ProjectIndexCatchUp,
        index: ProjectKnowledgeRepository,
        graph: GraphTraverser,
        policy: ProjectCandidatePolicy,
        observer: TargetCollectionObserver,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._sync = sync
        self._index = index
        self._graph = graph
        self._policy = policy
        self._floor = ScoreFloorDto(policy.trigram_threshold, policy.semantic_threshold)
        self._observer = observer
        self._monotonic = monotonic

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        """이번 회의의 주요 명제 중 후보가 가까운 것만 출발로 남기고, 후보에서 저장된 관계를 따라 이웃을 더합니다.

        견줄 명제가 없으면 서버도 색인도 읽지 않습니다. 모으는 도중 다른 확정이 승인 버전을 올려도 다시
        모으지 않습니다 — 관계 확장은 버전을 고정하지 않고 그때의 현재를 읽습니다(APP-922).
        """
        proposals = tuple(
            item
            for item in inputs.current_items
            if item.kind in SOURCE_KINDS and item.task_status is not TaskStatus.COMPLETED
        )
        if not proposals:
            return ProjectRelationInputDto(inputs, (), (), ())
        started = self._monotonic()
        try:
            await self._sync.catch_up(reader, inputs.project_id, inputs.approval_version)
            collected, report = await self._collect(reader, inputs, proposals)
        except asyncio.CancelledError:
            self._report_failure(len(proposals), "cancelled", "CancelledError", started)
            raise
        except KnowledgeReadError as error:
            self._report_failure(len(proposals), "failure", error.code, started)
            raise
        except Exception as error:
            self._report_failure(len(proposals), "failure", type(error).__name__, started)
            raise
        self._observer.report_collection(replace(report, elapsed_ms=self._elapsed_ms(started)))
        return collected

    def _report_failure(
        self,
        proposals: int,
        outcome: Literal["failure", "cancelled"],
        error_type: str,
        started: float,
    ) -> None:
        """모으기를 끝내지 못한 한 번입니다. 쌍과 도착 항목의 수는 없습니다."""
        self._observer.report_collection(
            TargetCollectionReportDto(
                proposals, self._elapsed_ms(started), outcome=outcome, error_type=error_type
            )
        )

    def _elapsed_ms(self, started: float) -> float:
        return max(0.0, (self._monotonic() - started) * 1000)

    async def _collect(
        self,
        reader: KnowledgeReaderDto,
        inputs: MeetingInputDto,
        proposals: tuple[MeetingProposalDto, ...],
    ) -> tuple[ProjectRelationInputDto, TargetCollectionReportDto]:
        """명제마다 후보를 재서 출발을 고르고 넓혀, 모은 입력과 그 보고를 돌려줍니다."""
        measured = await self._index.find_eligible_scores(inputs.project_id, proposals, self._floor)
        kept = _closest_sources(measured.per_query, self._policy.max_source_proposals)
        chosen = tuple(self._candidates_of(measured.per_query[at]) for at in kept)
        start = tuple(dict.fromkeys(reference for references in chosen for reference in references))
        targets, relations = await self._expand_targets(reader, inputs.project_id, start)
        sources = tuple(
            ProjectRelationSourceDto(
                proposals[at].reference,
                tuple(
                    targets[reference.id].reference
                    for reference in references
                    if reference.id in targets
                ),
            )
            for at, references in zip(kept, chosen, strict=True)
        )
        report = TargetCollectionReportDto(
            len(proposals),
            measured=measured.pairs,
            eligible=sum(map(len, measured.per_query)),
            sources=len(sources),
            candidates=sum(map(len, chosen)),
            targets=len(targets),
        )
        return ProjectRelationInputDto(inputs, sources, tuple(targets.values()), relations), report

    async def _expand_targets(
        self,
        reader: KnowledgeReaderDto,
        project_id: Tsid,
        start: tuple[ApprovedReferenceDto, ...],
    ) -> tuple[dict[Tsid, ApprovedItemDto], tuple[ApprovedRelationDto, ...]]:
        """후보를 색인에서 읽고 저장된 관계를 따라 현재 이웃을 더합니다. 관계는 실은 항목끼리의 것만 둡니다.

        색인 읽기와 서버 관계 확장은 서로를 기다리지 않아 함께 돌립니다. 하나가 실패하면 다른 하나를 거둡니다.
        """
        if not start:
            return {}, ()
        request = GraphTraversalDto(
            project_id, None, start, TraversalDirection.BOTH, self._policy.expansion_depth
        )
        try:
            async with asyncio.TaskGroup() as group:
                indexed = group.create_task(self._index.find_all_by_references(project_id, start))
                expanded = group.create_task(self._graph.traverse(reader, request))
        except BaseExceptionGroup as grouped:
            raise unwrap_error(grouped) from None
        # 확장은 버전을 고정하지 않아 색인보다 revision 이 오른 항목이 옵니다. 같은 항목은 서버의 현재 것 하나로 둡니다.
        targets = {item.reference.id: item for item in indexed.result()}
        traversal = expanded.result()
        targets.update((item.reference.id, item) for item in traversal.items if item.current)
        targets = {
            key: item
            for key, item in targets.items()
            if item.task_status is not TaskStatus.COMPLETED
        }
        shown = {item.reference for item in targets.values()}
        relations = tuple(
            relation
            for relation in traversal.relations
            if {relation.source, relation.target} <= shown
        )
        return targets, relations

    def _candidates_of(
        self, eligible: tuple[KnowledgeScoreDto, ...]
    ) -> tuple[ApprovedReferenceDto, ...]:
        """문턱을 넘은 항목을 두 축 순위로 합쳐 후보 상한까지 고릅니다.

        의미 축은 임베딩이 있는 항목끼리만 세우고, 동점은 항목 id 순입니다.
        """
        order = {item.reference: position for position, item in enumerate(eligible)}
        ranks = [ranks_of({item.reference: item.surface for item in eligible}, order)]
        embedded = {item.reference: item.semantic for item in eligible if item.semantic is not None}
        if embedded:
            ranks.append(ranks_of(embedded, order))
        fused = sorted(
            eligible,
            key=lambda item: (-fused_score(ranks, item.reference), order[item.reference]),
        )
        return tuple(item.reference for item in fused[: self._policy.max_candidates])


def _closest_sources(
    eligible: tuple[tuple[KnowledgeScoreDto, ...], ...], limit: int
) -> tuple[int, ...]:
    """후보가 있는 명제를 가장 가까운 후보의 두 축 순위로 줄 세워 `limit` 개까지 남긴 자리입니다.

    축의 스케일이 달라 명제마다 축별 최고값으로 순위를 세우고 RRF 로 합칩니다. 동점은 회의 순서이고,
    남긴 자리는 회의 순서로 돌려줍니다.
    """
    present = [at for at, items in enumerate(eligible) if items]
    order = {at: at for at in present}
    surface = {at: max(item.surface for item in eligible[at]) for at in present}
    semantic = {
        at: max(values)
        for at in present
        if (values := [value for value in map(_semantic, eligible[at]) if value is not None])
    }
    ranks = [ranks_of(surface, order), ranks_of(semantic, order)]
    ranked = sorted(present, key=lambda at: (-fused_score(ranks, at), at))
    return tuple(sorted(ranked[:limit]))


def _semantic(score: KnowledgeScoreDto) -> float | None:
    """의미 점수입니다. 영벡터의 NaN 은 없는 것으로 봅니다."""
    value = score.semantic
    return None if value is None or math.isnan(value) else value

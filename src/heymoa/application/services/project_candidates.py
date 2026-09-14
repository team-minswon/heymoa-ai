"""프로젝트 대비 판정의 도착 항목을 모읍니다. 색인을 따라잡고, 두 축 순위로 후보를 고른 뒤 저장된
관계로 넓힙니다."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.knowledge_graph import GraphTraversal
from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInput,
    ProjectRelationSource,
)
from heymoa.application.dto.meeting_analysis.report import TargetCollectionReport
from heymoa.application.dto.meeting_analysis.review import ReviewItem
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
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.application.interfaces.meeting_analysis import TargetCollectionObserver
from heymoa.application.interfaces.project_knowledge_index import (
    KnowledgeAxes,
    ProjectIndexCatchUp,
    ProjectKnowledgeIndex,
)
from heymoa.application.policies.meeting_analysis import ProjectCandidatePolicy
from heymoa.application.services.rank_fusion import fused_score, ranks_of
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection

__all__ = ["ProjectCandidates"]


class ProjectCandidates:
    def __init__(
        self,
        sync: ProjectIndexCatchUp,
        index: ProjectKnowledgeIndex,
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
        self._observer = observer
        self._monotonic = monotonic

    async def collect_targets(
        self, reader: KnowledgeReader, inputs: MeetingInput
    ) -> ProjectRelationInput:
        """이번 회의의 현재 명제마다 후보를 고르고, 후보에서 저장된 관계를 따라 이웃을 더합니다.

        현재 명제가 없으면 서버도 색인도 읽지 않습니다. 모으는 도중 다른 확정이 승인 버전을 올리거나 다른
        분석이 색인을 옮겨 CONFLICT 가 나면 서버의 현재 버전으로 다시 모읍니다. 그래서 도착 항목은
        요청 버전보다 새 버전의 것일 수 있습니다(서버는 대조하지 않습니다).

        Raises:
            KnowledgeReadError: CONFLICT 가 아닌 거절이거나, 다시 모으는 상한을 넘어서도 CONFLICT 일 때.
        """
        proposals = inputs.current_items
        if not proposals:
            return ProjectRelationInput(inputs, (), (), ())
        started = self._monotonic()
        recollections = 0
        while (
            collected := await self._attempt(reader, inputs, proposals, recollections, started)
        ) is None:
            recollections += 1
        return collected

    async def _attempt(
        self,
        reader: KnowledgeReader,
        inputs: MeetingInput,
        proposals: tuple[MeetingProposal | ReviewItem, ...],
        recollections: int,
        started: float,
    ) -> ProjectRelationInput | None:
        """따라잡고 한 번 모읍니다. 다시 모을 충돌이면 None 이고, 끝나면 성공이든 실패든 보고를 남깁니다."""
        expected = inputs.approval_version if recollections == 0 else None
        try:
            version = await self._sync.catch_up(reader, inputs.project_id, expected)
            collected, report = await self._collect_at_version(reader, inputs, proposals, version)
        except KnowledgeReadError as error:
            if (
                error.code is KnowledgeReadFailure.CONFLICT
                and recollections < self._policy.max_recollections
            ):
                return None
            failure = _failure(len(proposals), recollections, error.code, self._elapsed_ms(started))
            self._observer.report_collection(failure)
            raise
        except asyncio.CancelledError:
            cancelled = _failure(
                len(proposals), recollections, "CancelledError", self._elapsed_ms(started)
            )
            self._observer.report_collection(replace(cancelled, outcome="cancelled"))
            raise
        except Exception as error:
            failure = _failure(
                len(proposals), recollections, type(error).__name__, self._elapsed_ms(started)
            )
            self._observer.report_collection(failure)
            raise
        elapsed_ms = self._elapsed_ms(started)
        self._observer.report_collection(
            replace(report, recollections=recollections, elapsed_ms=elapsed_ms)
        )
        return collected

    def _elapsed_ms(self, started: float) -> float:
        return max(0.0, (self._monotonic() - started) * 1000)

    async def _collect_at_version(
        self,
        reader: KnowledgeReader,
        inputs: MeetingInput,
        proposals: tuple[MeetingProposal | ReviewItem, ...],
        version: int,
    ) -> tuple[ProjectRelationInput, TargetCollectionReport]:
        """승인 버전 하나로 후보를 고르고 넓혀, 모은 입력과 그 보고를 돌려줍니다.

        Raises:
            KnowledgeReadError: 색인을 읽는 사이 다른 교체가 색인을 그 승인 버전에서 옮겼을 때 CONFLICT.
                옛 교체는 색인을 되돌리지 못하므로, 다 읽은 뒤에도 같은 버전이면 읽는 내내 그 버전입니다.
        """
        measured = await self._index.measure_axes(
            inputs.project_id, tuple(item.content for item in proposals)
        )
        eligible = tuple(self._eligible_of(axes) for axes in measured)
        chosen = tuple(self._candidates_of(items) for items in eligible)
        start = tuple(dict.fromkeys(reference for references in chosen for reference in references))
        targets, relations = await self._expand_targets(reader, inputs.project_id, version, start)
        if await self._index.load_version(inputs.project_id) != version:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
        sources = tuple(
            ProjectRelationSource(
                item.reference,
                tuple(reference for reference in references if reference in targets),
            )
            for item, references in zip(proposals, chosen, strict=True)
        )
        report = TargetCollectionReport(
            len(proposals),
            measured=sum(map(len, measured)),
            eligible=sum(map(len, eligible)),
            candidates=sum(map(len, chosen)),
            targets=len(targets),
        )
        return ProjectRelationInput(inputs, sources, tuple(targets.values()), relations), report

    async def _expand_targets(
        self,
        reader: KnowledgeReader,
        project_id: Tsid,
        version: int,
        start: tuple[ApprovedReference, ...],
    ) -> tuple[dict[ApprovedReference, ApprovedItem], tuple[ApprovedRelation, ...]]:
        """후보를 색인에서 읽고 저장된 관계를 따라 현재 이웃을 더합니다. 관계는 실은 항목끼리의 것만 둡니다."""
        if not start:
            return {}, ()
        targets = {item.reference: item for item in await self._index.load_items(project_id, start)}
        traversal = await self._graph.traverse(
            reader,
            GraphTraversal(
                project_id, version, start, TraversalDirection.BOTH, self._policy.expansion_depth
            ),
        )
        for item in traversal.items:
            if item.current:
                targets.setdefault(item.reference, item)
        relations = tuple(
            relation
            for relation in traversal.relations
            if {relation.source, relation.target} <= targets.keys()
        )
        return targets, relations

    def _eligible_of(self, axes: tuple[KnowledgeAxes, ...]) -> tuple[KnowledgeAxes, ...]:
        """어느 축으로도 문턱을 넘지 못한 항목은 순위에 올리지 않습니다."""
        policy = self._policy
        return tuple(
            item
            for item in axes
            if item.surface >= policy.trigram_threshold
            or (item.semantic is not None and item.semantic >= policy.semantic_threshold)
        )

    def _candidates_of(self, eligible: tuple[KnowledgeAxes, ...]) -> tuple[ApprovedReference, ...]:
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


def _failure(
    proposals: int, recollections: int, error_type: str, elapsed_ms: float
) -> TargetCollectionReport:
    """모으기를 끝내지 못한 한 번입니다. 쌍과 도착 항목의 수는 없습니다."""
    return TargetCollectionReport(
        proposals, recollections, elapsed_ms, outcome="failure", error_type=error_type
    )

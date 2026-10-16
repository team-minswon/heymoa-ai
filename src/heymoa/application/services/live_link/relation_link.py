"""회의 중 관계 thread 의 걸음들과, 관계 호출의 입력·답을 「결정의 이유」 간선으로 되돌리는 규칙입니다.

간선은 코드가 정합니다. 모델은 결정마다 이유 후보 사실을 고르고 각각이 그 선택에 어느 쪽인지만 적습니다.
유리이고 후보 안이며 종류 규칙에 맞을 때만 이유 → 결정 방향으로 남깁니다. 어긋난 칸은 그 칸만 버립니다.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.agendas import ApplyStepDto, DueNoteDto, SettleProposalDto
from heymoa.application.dto.relations import (
    EndpointChangeDto,
    RelateAnswerDto,
    RelateRequestDto,
    Stance,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import LinkQueue, NoteAgendas
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.proposal_index import ProposalIndexReader, RelatedQueryDto
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationLedgerAuthError,
    RelationLedgerError,
    RelationLedgerRejectedError,
    RelationLinker,
    RelationProgress,
)
from heymoa.application.policies.agendas import AgendaSettlePolicy, RelationCandidatePolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.agendas.live_inputs import TranscriptTexts, load_live_proposals
from heymoa.application.services.live_link.agenda_link import is_retryable as is_agenda_retryable
from heymoa.application.services.live_link.relation_candidates import pick_candidates
from heymoa.application.services.relations.lifecycle import (
    ObservedChange,
    RelationContext,
    propose_relation,
    react_to_change,
    rejected_evidence,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationEventVo,
    fold_relation_events,
    split_foldable_events,
)

__all__ = ["RelationLinkDto", "RelationLinkSteps", "build_relate_request", "to_reason_edges"]

logger = logging.getLogger(__name__)

_REASON_KIND = "SUPPORTS"
"""「결정의 이유」의 계약 관계 종류입니다."""
_REASON_EVIDENCE = "결정의 이유"
"""제안 근거입니다. 사람이 기각한 관계는 같은 근거로 다시 제안하지 않습니다."""

type ReasonEdge = tuple[Tsid, Tsid]
"""(이유 명제 id, 결정 명제 id)."""


def build_relate_request(
    new: Sequence[SettleProposalDto],
    older: Sequence[SettleProposalDto],
    candidates: Mapping[Tsid, tuple[Tsid, ...]],
    policy: RelationCandidatePolicy,
) -> RelateRequestDto:
    """새 명제 기준 후보를 결정 기준으로 다시 묶어, 같은 쌍을 한 번만 싣습니다. 결정·사실 모두 근거 순서입니다.

    새 결정이든, 새 사실의 후보로 걸린 옛 결정이든 결정마다 한 줄입니다.
    """
    by_id = {p.id: p for p in (*older, *new)}
    rows: dict[Tsid, list[Tsid]] = {}
    for item, partners in candidates.items():
        for partner in partners:
            edge = _oriented(item, partner, by_id, policy)
            if edge is None:
                continue
            fact, decision = edge
            row = rows.setdefault(decision, [])
            if fact not in row:
                row.append(fact)

    def at(proposal: Tsid) -> int:
        return by_id[proposal].last_sequence

    # 결정마다 후보 상한을 다시 겁니다. 넘치면 결정에 가장 가까운(늦은) 사실을 남깁니다
    cap = policy.max_candidates
    ordered = {
        d: tuple(sorted(fs, key=at)[-cap:])
        for d, fs in sorted(rows.items(), key=lambda r: at(r[0]))
    }
    shown = set(ordered) | {f for fs in ordered.values() for f in fs}
    return RelateRequestDto(
        proposals=tuple(sorted((by_id[p] for p in shown), key=lambda p: p.last_sequence)),
        candidates=ordered,
    )


def to_reason_edges(request: RelateRequestDto, answer: RelateAnswerDto) -> tuple[ReasonEdge, ...]:
    """유리하다고 답한 후보 안의 쌍만 이유 → 결정으로 남깁니다."""
    edges: list[ReasonEdge] = []
    for cell in answer.cells:
        if cell.stance is not Stance.FOR:
            continue
        if cell.fact not in request.candidates.get(cell.decision, ()):
            continue
        edge = (cell.fact, cell.decision)
        if edge not in edges:
            edges.append(edge)
    return tuple(edges)


def _oriented(
    a: Tsid, b: Tsid, by_id: Mapping[Tsid, SettleProposalDto], policy: RelationCandidatePolicy
) -> ReasonEdge | None:
    """(이유, 결정) 방향입니다. 종류 규칙에 안 맞으면 None 입니다."""
    kind_a, kind_b = by_id[a].kind, by_id[b].kind
    if kind_a in policy.sources and kind_b in policy.targets:
        return (a, b)
    if kind_b in policy.sources and kind_a in policy.targets:
        return (b, a)
    return None


@dataclass(frozen=True, slots=True)
class RelationLinkDto:
    """관계 구간 하나의 호출 결과입니다. 적용 전까지 thread 가 들고 있습니다."""

    new: tuple[Tsid, ...]
    """이번 구간에 관계를 본 새 명제입니다. 커서가 전진하면 본 것으로 남깁니다."""
    edges: tuple[ReasonEdge, ...]
    changes: tuple[EndpointChangeDto, ...]
    """이번에 반응할 끝점 변화입니다. 커서가 전진하면 그만큼 지웁니다."""
    consumed: str | None = None
    """관계 호출에서 소비한 실패의 오류 종류입니다."""

    def has_events(self) -> bool:
        """원장에 쓸 것이 있을 수 있나입니다."""
        return bool(self.edges or self.changes)


class RelationLinkSteps:
    def __init__(  # noqa: PLR0913 — 걸음 셋이 각자 읽는 정본이 달라 하나로 묶을 자리가 없습니다
        self,
        runs: LiveRuns,
        texts: TranscriptTexts,
        index: ProposalIndexReader,
        agendas: NoteAgendas,
        linker: RelationLinker,
        progress: RelationProgress,
        ledger: RelationEventRepository,
        queue: LinkQueue,
        policy: AgendaSettlePolicy,
        relations: RelationPolicy,
    ) -> None:
        self._runs, self._texts, self._index = runs, texts, index
        self._agendas, self._linker = agendas, linker
        self._progress, self._ledger, self._queue = progress, ledger, queue
        self._policy, self._relations = policy, relations

    async def link(self, note: DueNoteDto) -> RelationLinkDto:
        """새 명제의 후보를 골라 관계를 묻습니다. 다시 할 실패는 올리고, 그 밖은 간선 없는 결과입니다.

        그 밖의 실패도 새 명제를 본 것으로 남깁니다. 같은 요청에 같은 답이 오는 실패를 매 구간 다시 묻지 않습니다.
        """
        changes = await self._progress.find_endpoint_changes(note.note_id)
        new, older = await self._split_new(note)
        ids = tuple(p.id for p in new)
        if not new:
            return RelationLinkDto((), (), changes)
        try:
            edges = await self._link_new(note, new, older)
        except Exception as error:
            if is_retryable(error):
                raise
            logger.warning(
                "회의 중 관계 호출 실패: note_id=%s error_type=%s",
                note.note_id,
                type(error).__name__,
            )
            return RelationLinkDto(ids, (), changes, type(error).__name__)
        return RelationLinkDto(ids, edges, changes)

    async def hold_claim(self, note_id: Tsid, owner: Tsid) -> bool:
        return await self._queue.extend_claim(note_id, owner, self._policy.lease_seconds)

    async def apply(self, note: DueNoteDto, link: RelationLinkDto, cycle_key: Tsid) -> ApplyStepDto:
        """끝점 변화 반응과 새 간선을 원장에 한 번에 덧붙입니다. 쓸 것이 없으면 부르지 않습니다.

        같은 `cycle_key` 로 다시 보내면 원장이 첫 응답을 돌려주므로, 밀린 실행을 이어 돌려도 사건이 한 번만 남습니다.
        """
        try:
            events = await self._events(note, link)
            if not events:
                return ApplyStepDto(applied=False)
            reasons = await self._ledger.save_all(note.note_id, cycle_key, events)
        except Exception as error:
            if is_retryable(error):
                raise
            logger.warning(
                "회의 중 관계 쓰기 실패: note_id=%s error_type=%s",
                note.note_id,
                type(error).__name__,
            )
            return ApplyStepDto(applied=False, consumed=type(error).__name__)
        rejected = [reason for reason in reasons if reason is not None]
        if rejected:
            # 원장은 사건마다 받거나 거절합니다. 거절은 같은 사건을 다시 보내도 같아 소비하고 사유만 남깁니다
            return ApplyStepDto(
                applied=len(rejected) < len(reasons), consumed=f"ledger_rejected:{rejected[0]}"
            )
        return ApplyStepDto(applied=True)

    async def advance(
        self, note_id: Tsid, batches: int, link: RelationLinkDto, cycle_key: Tsid
    ) -> None:
        """관계 커서를 옮기고, 본 새 명제를 남기고, 반응한 끝점 변화를 지웁니다. 같은 구간의 재실행은 건너뜁니다."""
        await self._progress.record_relation_advance(
            note_id, cycle_key, batches, [str(p) for p in link.new], len(link.changes)
        )

    async def _split_new(
        self, note: DueNoteDto
    ) -> tuple[list[SettleProposalDto], list[SettleProposalDto]]:
        """열린 명제를 이번 구간의 새 명제와 이미 본 명제로 가릅니다. 읽기 실패는 그대로 올립니다.

        아직 색인·임베딩이 안 끝난 명제는 새 명제에서 빼 다음 구간으로 미룹니다. 지금 보면 의미 축 없이
        판정된 채 본 것으로 남아 다시 묻지 않습니다.
        """
        proposals = await load_live_proposals(self._runs, self._texts, note)
        linked = await self._progress.find_linked_proposals(note.note_id)
        ready = await self._progress.find_ready_proposals(note.note_id)
        return (
            [p for p in proposals if str(p.id) not in linked and str(p.id) in ready],
            [p for p in proposals if str(p.id) in linked],
        )

    async def _link_new(
        self, note: DueNoteDto, new: list[SettleProposalDto], older: list[SettleProposalDto]
    ) -> tuple[ReasonEdge, ...]:
        probes = [RelatedQueryDto(p.id, f"{p.content} {p.evidence_text}") for p in new]
        measured = await self._index.find_related_scores(note.note_id, probes)
        similarities = {
            p.id: {s.proposal_id: s.semantic or 0.0 for s in scores}
            for p, scores in zip(new, measured, strict=True)
        }
        prior = await self._agendas.load_agendas(note.note_id)
        candidates_policy = self._policy.relation_candidates
        picked = pick_candidates(new, older, similarities, prior, candidates_policy)
        if not picked:
            return ()
        request = build_relate_request(new, older, picked, candidates_policy)
        if not request.candidates:
            return ()
        answer = await self._linker.link_relations(request, str(note.note_id))
        if answer is None:
            return ()
        return to_reason_edges(request, answer)

    async def _events(self, note: DueNoteDto, link: RelationLinkDto) -> list[RelationEventVo]:
        watermark = note.watermark_sequence
        snapshot = await self._runs.load_batch_snapshot(
            note.note_id, from_sequence=watermark, to_sequence=watermark
        )
        read = await self._ledger.find_history_by_note_id(note.note_id)
        history, unfoldable = split_foldable_events(read.events)
        if read.dropped or unfoldable:
            logger.warning(
                "관계 이력 일부 버림: note_id=%s unreadable=%s unfoldable=%s",
                note.note_id,
                read.dropped,
                len(unfoldable),
            )
        # 철회된 끝점은 적용 뒤 스냅숏에 없어, 적어 둔 적용 전 종류·판으로 반응합니다
        kinds = {c.proposition: c.kind for c in link.changes}
        revisions = {c.proposition: c.revision for c in link.changes}
        kinds |= {str(p.id): p.kind for p in snapshot.proposals}
        revisions |= {str(p.id): p.revision for p in snapshot.proposals}
        context = RelationContext(
            fold_relation_events(history), kinds, revisions, rejected_evidence(history)
        )
        recorded = set(history)
        events: list[RelationEventVo] = []
        for change in link.changes:
            observed = ObservedChange(change.proposition, change.change)
            reacted = react_to_change(context.with_events(events), observed, self._relations)
            # 같은 끝점이 한 구간에 두 번 바뀌면 같은 반응이 나옵니다. 원장은 사건마다 받아 두 번 남습니다
            events += [e for e in reacted if e not in recorded and e not in events]
        for source, target in link.edges:
            edge = RelationEdgeVo(str(source), str(target), _REASON_KIND)
            if not self._accepts(edge, context):
                continue
            events += propose_relation(
                context.with_events(events), edge, _REASON_EVIDENCE, self._relations
            )
        return events

    def _accepts(self, edge: RelationEdgeVo, context: RelationContext) -> bool:
        """두 끝점이 지금 판에 있고 계약의 관계 정의가 그 종류 쌍을 받나입니다. 아니면 그 간선만 건너뜁니다."""
        source, target = context.kinds.get(edge.source), context.kinds.get(edge.target)
        if source is None or target is None:
            return False
        return self._relations.accepts(edge.kind, source, target)


def is_retryable(error: Exception) -> bool:
    """다시 하면 달라질 실패입니다. 원장의 거절과 인증 실패는 같은 요청에 같은 답이라 아닙니다.

    인증 실패는 같은 토큰을 쓰는 실시간 lane 이 `BLOCKED_AUTH` 로 서고, 연결 대기는 그 회의를 집지 않습니다.
    """
    if isinstance(error, (RelationLedgerRejectedError, RelationLedgerAuthError)):
        return False
    return is_agenda_retryable(error) or isinstance(error, RelationLedgerError)

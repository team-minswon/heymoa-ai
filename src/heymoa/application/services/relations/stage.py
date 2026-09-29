"""한 cycle의 관계 단계입니다. 끝점 변화에 반응하고, 새 명제의 관계를 물어 이력에 덧붙입니다.

이력은 cycle 끝에 한 번만 덧붙입니다. 판정이 중간에 실패하면 아무것도 쓰지 않으므로 같은
cycle을 다시 돌려도 사건이 겹치지 않습니다. 판정받은 명제는 이력을 쓴 **뒤에** 기록합니다 —
기록이 빠지면 같은 명제를 한 번 더 물을 뿐이지만, 먼저 기록하고 이력을 못 쓰면 판정을 잃습니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationArrivals,
    RelationJudge,
    RelationLedger,
)
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.answers import (
    AnswerRejection,
    RejectionReason,
    resolve_answers,
)
from heymoa.application.services.relations.candidates import (
    CandidateScope,
    build_questions,
    compose_candidates,
)
from heymoa.application.services.relations.lifecycle import (
    ObservedChange,
    RelationContext,
    propose_relation,
    react_to_change,
    rejected_evidence,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    Reaction,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    fold_relation_events,
)

__all__ = ["RelationArrival", "RelationCycle", "RelationCycleOutcome", "RelationStage"]


@dataclass(frozen=True, slots=True)
class RelationArrival:
    proposition: str
    content: str
    utterance: str
    evidence: str
    """근거 발화의 식별자입니다. 사람이 기각한 관계를 같은 근거로 다시 제안하지 않는 데 씁니다."""
    scope: CandidateScope


@dataclass(frozen=True, slots=True)
class RelationCycle:
    note_id: Tsid
    arrivals: Sequence[RelationArrival]
    changes: Sequence[ObservedChange]
    kinds: Mapping[str, ProposalKind]
    """변화가 반영된 뒤 명제의 종류입니다. 새 명제와 후보가 전부 들어 있어야 합니다."""
    revisions: Mapping[str, int]
    """변화가 반영된 뒤 명제의 판입니다. `kinds`의 명제가 전부 들어 있어야 합니다."""
    contents: Mapping[str, str]
    context: Sequence[str] = ()
    """새 명제 앞의 전사 줄입니다. 정책의 `context_lines`만큼만 보여 줍니다."""

    def __post_init__(self) -> None:
        if missing := set(self.kinds) - set(self.revisions):
            raise ValueError(f"판이 없는 명제가 있습니다: {sorted(missing)}")


@dataclass(frozen=True, slots=True)
class RelationCycleOutcome:
    events: tuple[RelationEvent, ...]
    rejections: tuple[AnswerRejection, ...]
    judged: int
    """판정을 부른 새 명제 수입니다. 물을 후보가 없거나 이미 물어본 명제는 세지 않습니다."""


class RelationStage:
    def __init__(
        self,
        ledger: RelationLedger,
        arrivals: RelationArrivals,
        judge: RelationJudge,
        policy: RelationPolicy,
    ):
        self._ledger = ledger
        self._arrivals = arrivals
        self._judge = judge
        self._policy = policy

    @property
    def policy(self) -> RelationPolicy:
        """cycle 입력을 만드는 쪽이 후보 상한을 읽습니다."""
        return self._policy

    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        """cycle 입력을 만드는 쪽이 도착을 고르는 데 씁니다."""
        return await self._arrivals.load_judged_propositions(note_id)

    async def run(self, cycle: RelationCycle) -> RelationCycleOutcome:
        history = await self._ledger.load_events(cycle.note_id)
        added: list[RelationEvent] = []
        for change in cycle.changes:
            added += react_to_change(_context(cycle, history, added), change, self._policy)
        gone = self._gone(cycle)
        rejections: list[AnswerRejection] = []
        judged = 0
        asked = {event.edge.source for event in history}
        for arrival in cycle.arrivals:
            if arrival.proposition in asked:
                continue
            query = self._query(cycle, arrival, gone)
            if query is None:
                continue
            judged += 1
            answers = await self._judge.judge_relations(query)
            resolved = resolve_answers(
                arrival.proposition,
                query.kind,
                query.questions,
                answers,
                cycle.kinds,
                self._policy,
                _open_from(arrival.proposition, _context(cycle, history, added)),
            )
            rejections += resolved.rejections
            added += self._recheck(cycle, history, added, resolved.recheck)
            for edge in resolved.edges:
                added += self._propose(cycle, history, added, edge, arrival.evidence)
            for held in _held_for_review(arrival.proposition, resolved.rejections):
                added += self._hold(cycle, history, added, held, arrival.evidence)
        if added:
            await self._ledger.append_events(cycle.note_id, len(history), added)
        if cycle.arrivals:
            await self._arrivals.record_judged_propositions(
                cycle.note_id, [arrival.proposition for arrival in cycle.arrivals]
            )
        return RelationCycleOutcome(tuple(added), tuple(rejections), judged)

    def _gone(self, cycle: RelationCycle) -> frozenset[str]:
        """이번 cycle에 사라진 명제입니다. 새 관계의 끝점이 될 수 없습니다."""
        closing = (Reaction.INVALIDATE, Reaction.REPOINT)
        return frozenset(
            change.proposition
            for change in cycle.changes
            if self._policy.reactions[change.change] in closing
        )

    def _query(
        self, cycle: RelationCycle, arrival: RelationArrival, gone: frozenset[str]
    ) -> RelationQuery | None:
        kind = cycle.kinds[arrival.proposition]
        scope = CandidateScope(
            *(
                [item for item in items if item not in gone]
                for items in (
                    arrival.scope.cycle_group,
                    arrival.scope.agenda_segment,
                    arrival.scope.retrieved,
                )
            )
        )
        candidates = compose_candidates(arrival.proposition, kind, scope, cycle.kinds, self._policy)
        questions = build_questions(kind, candidates, cycle.kinds, self._policy)
        if not questions:
            return None
        return RelationQuery(
            cycle.note_id,
            kind,
            arrival.content,
            arrival.utterance,
            cycle.context[-self._policy.context_lines :] if self._policy.context_lines else (),
            questions,
            cycle.contents,
        )

    def _propose(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEvent],
        added: Sequence[RelationEvent],
        edge: RelationEdge,
        evidence: str,
    ) -> tuple[RelationEvent, ...]:
        return propose_relation(_context(cycle, history, added), edge, evidence, self._policy)

    def _recheck(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEvent],
        added: Sequence[RelationEvent],
        edges: Sequence[RelationEdge],
    ) -> list[RelationEvent]:
        context = _context(cycle, history, added)
        return [
            context.event(RelationEventType.FLAGGED, edge, reason="PAIR_OVERLAP") for edge in edges
        ]

    def _hold(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEvent],
        added: Sequence[RelationEvent],
        edge: RelationEdge,
        evidence: str,
    ) -> list[RelationEvent]:
        """겹침을 정하지 못한 관계는 제안하되 곧바로 재확인으로 보냅니다."""
        context = _context(cycle, history, added)
        events = list(propose_relation(context, edge, evidence, self._policy))
        if any(event.type is RelationEventType.ASSERTED for event in events):
            events.append(context.event(RelationEventType.FLAGGED, edge, reason="PAIR_REVIEW"))
        return events


def _context(
    cycle: RelationCycle, history: Sequence[RelationEvent], added: Sequence[RelationEvent]
) -> RelationContext:
    # ponytail: 사건마다 이력 전체를 다시 접습니다. 회의 하나의 관계 이력이 수천 건을 넘으면 증분으로 바꿉니다.
    events = [*history, *added]
    return RelationContext(
        fold_relation_events(events), cycle.kinds, cycle.revisions, rejected_evidence(events)
    )


def _open_from(source: str, context: RelationContext) -> dict[str, frozenset[str]]:
    kinds: dict[str, set[str]] = {}
    for edge, state in context.states.items():
        if edge.source == source and not state.status.is_closed():
            kinds.setdefault(edge.target, set()).add(edge.kind)
    return {target: frozenset(found) for target, found in kinds.items()}


def _held_for_review(source: str, rejections: Sequence[AnswerRejection]) -> list[RelationEdge]:
    return [
        RelationEdge(source, rejection.target, rejection.relation)
        for rejection in rejections
        if rejection.reason is RejectionReason.PAIR_REVIEW and rejection.target is not None
    ]

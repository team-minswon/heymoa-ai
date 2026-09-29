"""한 cycle의 관계 단계입니다. 끝점 변화에 반응하고, 새 명제의 관계를 물어 이력에 덧붙입니다.

쪼개는 선(250줄)을 조금 넘깁니다. 입력·결과 모양과 도착 하나의 판정 순서가 같은 이유로 바뀌어
한 파일에서 읽히게 둡니다. 입력 모양이 다른 lane 과 갈리면 그때 `dto/` 로 옮깁니다.

이력은 cycle 끝에 한 번만 덧붙입니다. 판정자 장애는 그 도착 하나만 관계 없음으로 닫고, 판정
상한에 걸린 도착은 판정받지 않은 채 다음 cycle로 넘깁니다 — 어느 쪽이든 앞서 끝난 도착의 사건과
끝점 반응은 남습니다. 판정받은 명제는 이력을 쓴 **뒤에** 기록합니다 —
기록이 빠지면 같은 명제를 한 번 더 물을 뿐이지만, 먼저 기록하고 이력을 못 쓰면 판정을 잃습니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import anyio

from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.proposal_index import RelatedProbe, ShortlistIndex
from heymoa.application.interfaces.relations import (
    RelationArrivals,
    RelationJudge,
    RelationLedger,
)
from heymoa.application.policies.classification import RetrievalPolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.live.retrieval import rank_proposals
from heymoa.application.services.relations.answers import (
    AnswerRejection,
    RejectionReason,
    resolve_answers,
)
from heymoa.application.services.relations.candidates import (
    CandidateScope,
    build_questions,
    compose_candidates,
    count_cut_candidates,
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

__all__ = [
    "RelationArrival",
    "RelationCounts",
    "RelationCycle",
    "RelationCycleOutcome",
    "RelationStage",
]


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
    deferred: int = 0
    """도착 상한(`max_arrivals`)에 밀려 이번에 묻지 않는 새 명제 수입니다."""

    def __post_init__(self) -> None:
        if missing := set(self.kinds) - set(self.revisions):
            raise ValueError(f"판이 없는 명제가 있습니다: {sorted(missing)}")


@dataclass(frozen=True, slots=True)
class RelationCounts:
    """관계 단계가 한 cycle에 한 일의 수입니다. 관측 어댑터가 그립니다."""

    judged: int = 0
    """판정을 부른 새 명제 수입니다. 물을 후보가 없거나 이미 물어본 명제는 세지 않습니다."""
    failed: int = 0
    """판정자가 답하지 못해 관계 없음으로 닫은 도착 수입니다. `judged`에 들어 있습니다."""
    deferred: int = 0
    """도착 상한이나 판정 상한에 걸려 다음 cycle로 넘긴 도착 수입니다."""
    questions: int = 0
    """판정자에게 물은 관계 × 후보 수입니다."""
    truncated_questions: int = 0
    """질문 하나의 후보 상한에 잘려 묻지 못한 관계 × 후보 수입니다."""


@dataclass(frozen=True, slots=True)
class RelationCycleOutcome:
    events: tuple[RelationEvent, ...]
    rejections: tuple[AnswerRejection, ...]
    counts: RelationCounts


@dataclass(frozen=True, slots=True)
class _Judged:
    """도착 하나를 판정한 결과입니다."""

    events: tuple[RelationEvent, ...] = ()
    rejections: tuple[AnswerRejection, ...] = ()
    called: bool = False
    failed: bool = False
    questions: int = 0
    truncated_questions: int = 0


class RelationStage:
    def __init__(
        self,
        ledger: RelationLedger,
        arrivals: RelationArrivals,
        judge: RelationJudge,
        policy: RelationPolicy,
        index: ShortlistIndex,
        ranking: RetrievalPolicy,
    ):
        """Args:
        index: 실시간 분류가 후보를 고르는 색인입니다. 관계 후보의 검색 몫도 여기서 고릅니다.
        ranking: 분류 선별의 축 가중치입니다(`live.yml` 의 `retrieval`). 같은 물음이라 같은 값을 씁니다.
        """
        self._ledger = ledger
        self._arrivals = arrivals
        self._judge = judge
        self._policy = policy
        self._index = index
        self._ranking = ranking

    @property
    def policy(self) -> RelationPolicy:
        """cycle 입력을 만드는 쪽이 후보 상한을 읽습니다."""
        return self._policy

    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        """cycle 입력을 만드는 쪽이 도착을 고르는 데 씁니다."""
        return await self._arrivals.load_judged_propositions(note_id)

    async def rank_related(
        self, note_id: Tsid, probes: Sequence[RelatedProbe], pool: Sequence[Proposal]
    ) -> tuple[tuple[Proposal, ...], ...]:
        """질의마다 `pool` 을 분류 선별과 같은 순위로 세웁니다. 색인 호출은 질의 수와 관계없이 하나입니다.

        **색인 실패를 최근순으로 덮지 않고 올립니다.** 덮으면 낮은 후보로 판정한 도착이 판정받은
        것으로 기록돼 다시 묻지 않습니다. 올리면 관계 단계만 실패하고 다음 cycle(끝난 회의는 다음
        색인 주기)이 같은 도착을 다시 묻습니다.
        """
        measured = await self._index.measure_related(note_id, probes)
        return tuple(rank_proposals(pool, axes, self._ranking) for axes in measured)

    async def run(self, cycle: RelationCycle, *, judging_seconds: float) -> RelationCycleOutcome:
        """끝점 변화에 반응하고 도착마다 관계를 물어 이력에 덧붙입니다.

        Args:
            judging_seconds: 도착 판정 전체에 쓰는 시간입니다. 이력 읽기·쓰기는 여기 들지 않습니다.
        """
        history = await self._ledger.load_events(cycle.note_id)
        added: list[RelationEvent] = []
        for change in cycle.changes:
            added += react_to_change(_context(cycle, history, added), change, self._policy)
        gone = self._gone(cycle)
        asked = frozenset(event.edge.source for event in history)
        results: list[_Judged] = []
        with anyio.move_on_after(judging_seconds):
            for arrival in cycle.arrivals:
                result = await self._judge_arrival(cycle, history, added, arrival, gone, asked)
                added += result.events
                results.append(result)
        settled = [arrival.proposition for arrival in cycle.arrivals[: len(results)]]
        if added:
            await self._ledger.append_events(cycle.note_id, len(history), added)
        if settled:
            await self._arrivals.record_judged_propositions(cycle.note_id, settled)
        return RelationCycleOutcome(
            tuple(added),
            tuple(rejection for result in results for rejection in result.rejections),
            _count(results, cycle.deferred + len(cycle.arrivals) - len(results)),
        )

    async def _judge_arrival(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEvent],
        added: Sequence[RelationEvent],
        arrival: RelationArrival,
        gone: frozenset[str],
        asked: frozenset[str],
    ) -> _Judged:
        """도착 하나의 관계를 묻습니다. 판정자 장애는 이 도착의 관계 없음입니다(09-28 결정)."""
        if arrival.proposition in asked:
            return _Judged()
        prepared = self._query(cycle, arrival, gone)
        if prepared is None:
            return _Judged()
        query, cut = prepared
        questions = sum(len(question.candidates) for question in query.questions)
        try:
            answers = await self._judge.judge_relations(query)
        except Exception:  # noqa: BLE001 — 한 도착의 장애가 다른 도착의 관계를 지우지 않게 합니다
            return _Judged(called=True, failed=True, questions=questions, truncated_questions=cut)
        events, rejections = self._apply_answers(cycle, history, added, arrival, query, answers)
        return _Judged(
            events, rejections, called=True, questions=questions, truncated_questions=cut
        )

    def _apply_answers(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEvent],
        added: Sequence[RelationEvent],
        arrival: RelationArrival,
        query: RelationQuery,
        answers: Mapping[str, Sequence[int]],
    ) -> tuple[tuple[RelationEvent, ...], tuple[AnswerRejection, ...]]:
        """답을 겹침 정책으로 풀어 제안·재확인 사건으로 옮깁니다."""
        resolved = resolve_answers(
            arrival.proposition,
            query.kind,
            query.questions,
            answers,
            cycle.kinds,
            self._policy,
            _open_from(arrival.proposition, _context(cycle, history, added)),
        )
        events = list(self._recheck(cycle, history, added, resolved.recheck))
        for edge in resolved.edges:
            events += self._propose(cycle, history, [*added, *events], edge, arrival.evidence)
        for held in _held_for_review(arrival.proposition, resolved.rejections):
            events += self._hold(cycle, history, [*added, *events], held, arrival.evidence)
        return tuple(events), tuple(resolved.rejections)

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
    ) -> tuple[RelationQuery, int] | None:
        """물을 질문과, 질문 하나의 후보 상한에 잘린 관계 × 후보 수입니다."""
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
        cut = count_cut_candidates(kind, candidates, cycle.kinds, self._policy)
        return RelationQuery(
            cycle.note_id,
            kind,
            arrival.content,
            arrival.utterance,
            cycle.context[-self._policy.context_lines :] if self._policy.context_lines else (),
            questions,
            cycle.contents,
        ), cut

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


def _count(results: Sequence[_Judged], deferred: int) -> RelationCounts:
    return RelationCounts(
        judged=sum(result.called for result in results),
        failed=sum(result.failed for result in results),
        deferred=deferred,
        questions=sum(result.questions for result in results),
        truncated_questions=sum(result.truncated_questions for result in results),
    )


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

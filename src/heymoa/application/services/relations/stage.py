"""관계 흐름 한 번의 규칙입니다. 끝점 변화에 반응하고, 새 명제의 관계를 물어 이력에 덧붙입니다.

세 단계로 나눕니다 — 읽기(`begin_round`) → 도착마다 판정(`ask_arrival`) → 반영(`finish_round`). 판정은 서로를 보지 않아
도착마다 따로 돌 수 있고, 반영은 도착 순서대로 앞 도착의 사건을 보며 한 번에 씁니다. 순서를 잇는
것은 관계 흐름 그래프입니다(`infrastructure/agent/live/relations/graph.py`).

쪼개는 선(250줄)을 조금 넘깁니다. 입력·결과 모양과 도착 하나의 판정 순서가 같은 이유로 바뀌어
한 파일에서 읽히게 둡니다.

판정자 장애·시간 초과는 그 도착 하나만 관계 없음으로 닫습니다. 판정받은 명제는 이력을 쓴 **뒤에**
기록합니다 — 기록이 빠지면 같은 명제를 한 번 더 물을 뿐이지만, 먼저 기록하고 이력을 못 쓰면 판정을 잃습니다.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import anyio

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.relations import RelationCountsDto, RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.proposal_index import ProposalIndexReader, RelatedQueryDto
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationJudge,
    RelationQueueRepository,
)
from heymoa.application.policies.classification import RetrievalPolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.live.retrieval import rank_proposals
from heymoa.application.services.relations.answers import (
    AnswerRejection,
    RejectionReason,
    ResolvedAnswers,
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
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    fold_relation_events,
    split_foldable_events,
)

__all__ = [
    "JudgedArrival",
    "RelationArrival",
    "RelationCycle",
    "RelationCycleOutcome",
    "RelationRound",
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
class RelationCycleOutcome:
    events: tuple[RelationEventVo, ...]
    rejections: tuple[AnswerRejection, ...]
    counts: RelationCountsDto


@dataclass(frozen=True, slots=True)
class RelationRound:
    """판정 전에 읽어 둔 것입니다. 도착마다의 판정은 이것만 봅니다."""

    cycle_key: Tsid
    """이 바퀴의 식별자입니다. 원장 덧붙이기의 멱등 키라 바퀴마다 새로 땁니다."""
    cycle: RelationCycle
    history: tuple[RelationEventVo, ...]
    reactions: tuple[RelationEventVo, ...]
    """끝점 변화에 반응한 사건입니다. 도착의 사건보다 먼저 덧붙입니다."""
    gone: frozenset[str]
    """이번에 사라진 명제입니다. 새 관계의 끝점이 될 수 없습니다."""
    asked: frozenset[str]
    """이력에 관계를 이미 남긴 명제입니다. 다시 묻지 않습니다."""
    dropped: int = 0
    """읽은 이력에서 생애주기 규칙을 어겨 뺀 사건 수입니다."""


@dataclass(frozen=True, slots=True)
class JudgedArrival:
    """도착 하나를 판정한 결과입니다. 묻지 않았으면 `query` 가 비어 있습니다."""

    arrival: RelationArrival
    query: RelationQueryDto | None = None
    answers: Mapping[str, Sequence[int]] | None = None
    failure: str | None = None
    """판정자가 답하지 못한 예외 유형입니다. 이 도착은 관계 없음으로 닫힙니다."""
    truncated_questions: int = 0

    @property
    def questions(self) -> int:
        if self.query is None:
            return 0
        return sum(len(question.candidates) for question in self.query.questions)


class RelationStage:
    def __init__(
        self,
        ledger: RelationEventRepository,
        arrivals: RelationQueueRepository,
        judge: RelationJudge,
        policy: RelationPolicy,
        index: ProposalIndexReader,
        ranking: RetrievalPolicy,
        *,
        identifier: Callable[[], Tsid] = new_tsid,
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
        self._identifier = identifier

    @property
    def policy(self) -> RelationPolicy:
        """cycle 입력을 만드는 쪽이 후보 상한을 읽습니다."""
        return self._policy

    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        """cycle 입력을 만드는 쪽이 도착을 고르는 데 씁니다."""
        return await self._arrivals.find_judged_by_note_id(note_id)

    async def rank_related(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto], pool: Sequence[ProposalDto]
    ) -> tuple[tuple[ProposalDto, ...], ...]:
        """질의마다 `pool` 을 분류 선별과 같은 순위로 세웁니다. 색인 호출은 질의 수와 관계없이 하나입니다.

        **색인 실패를 최근순으로 덮지 않고 올립니다.** 덮으면 낮은 후보로 판정한 도착이 판정받은
        것으로 기록돼 다시 묻지 않습니다. 올리면 관계 단계만 실패하고 다음 cycle(끝난 회의는 다음
        색인 주기)이 같은 도착을 다시 묻습니다.
        """
        measured = await self._index.find_related_scores(note_id, probes)
        return tuple(rank_proposals(pool, axes, self._ranking) for axes in measured)

    async def begin_round(self, cycle: RelationCycle) -> RelationRound:
        """이력을 읽고 끝점 변화에 반응합니다. 이력을 못 읽으면 올려 이 바퀴를 판정하지 않습니다.

        같은 판의 같은 반응이 이력에 이미 있으면 다시 만들지 않습니다. 앞 바퀴의 덧붙이기가 원장에는
        들어갔는데 응답을 못 받아 실패로 끝난 자리입니다.
        """
        history, dropped = split_foldable_events(
            await self._ledger.find_all_by_note_id(cycle.note_id)
        )
        recorded = set(history)
        reactions: list[RelationEventVo] = []
        for change in cycle.changes:
            reacted = react_to_change(_context(cycle, history, reactions), change, self._policy)
            reactions += [event for event in reacted if event not in recorded]
        return RelationRound(
            self._identifier(),
            cycle,
            history,
            tuple(reactions),
            self._gone(cycle),
            frozenset(event.edge.source for event in history),
            len(dropped),
        )

    async def ask_arrival(
        self, round_: RelationRound, arrival: RelationArrival, *, seconds: float
    ) -> JudgedArrival:
        """도착 하나의 관계를 묻습니다. 판정자 장애·시간 초과는 이 도착의 관계 없음입니다(09-28 결정).

        Args:
            seconds: 판정 호출 하나의 상한입니다.
        """
        if arrival.proposition in round_.asked:
            return JudgedArrival(arrival)
        linked = _linked_to(
            arrival.proposition, _context(round_.cycle, round_.history, round_.reactions)
        )
        prepared = self._query(round_.cycle, arrival, round_.gone, linked)
        if prepared is None:
            return JudgedArrival(arrival)
        query, cut = prepared
        try:
            with anyio.fail_after(seconds):
                answers = await self._judge.judge_relations(query)
        except Exception as error:  # noqa: BLE001 — 한 도착의 장애가 다른 도착의 관계를 지우지 않게 합니다
            return JudgedArrival(
                arrival, query, failure=type(error).__name__, truncated_questions=cut
            )
        return JudgedArrival(arrival, query, answers, truncated_questions=cut)

    async def finish_round(
        self, round_: RelationRound, judged: Sequence[JudgedArrival]
    ) -> RelationCycleOutcome:
        """판정을 도착 순서대로 사건으로 옮겨 원장에 한 번에 덧붙이고, 물은 도착을 판정받은 것으로 적습니다.

        덧붙이기가 실패하면 올립니다. 다음 바퀴는 원장에 이미 들어간 도착을 건너뜁니다(`RelationRound.asked`).
        """
        cycle = round_.cycle
        added = list(round_.reactions)
        rejections: list[AnswerRejection] = []
        for item in judged:
            if item.query is None or item.answers is None:
                continue
            events, rejected = self._apply_answers(
                cycle, round_.history, added, item.arrival, item.query, item.answers
            )
            added += events
            rejections += rejected
        refused: tuple[str, ...] = ()
        if added:
            results = await self._ledger.save_all(cycle.note_id, round_.cycle_key, added)
            refused = tuple(reason for reason in results if reason is not None)
        if judged:
            await self._arrivals.save_judged(
                cycle.note_id, [item.arrival.proposition for item in judged]
            )
        return RelationCycleOutcome(
            tuple(added), tuple(rejections), _count(judged, round_, refused)
        )

    def _apply_answers(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEventVo],
        added: Sequence[RelationEventVo],
        arrival: RelationArrival,
        query: RelationQueryDto,
        answers: Mapping[str, Sequence[int]],
    ) -> tuple[tuple[RelationEventVo, ...], tuple[AnswerRejection, ...]]:
        """답을 겹침 정책으로 풀어 제안·재확인 사건으로 옮깁니다.

        같은 바퀴의 앞 도착이 이 도착을 이미 가리켰으면 그 쌍의 답은 버립니다. 후보를 고를 때는 앞
        도착의 사건이 아직 없어서 여기서 다시 봅니다.
        """
        context = _context(cycle, history, added)
        existing = _open_from(arrival.proposition, context)
        resolved = _drop_linked_back(
            resolve_answers(
                arrival.proposition,
                query.kind,
                query.questions,
                answers,
                cycle.kinds,
                self._policy,
                existing,
            ),
            _linked_to(arrival.proposition, context) - set(existing),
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
        self,
        cycle: RelationCycle,
        arrival: RelationArrival,
        gone: frozenset[str],
        linked: frozenset[str],
    ) -> tuple[RelationQueryDto, int] | None:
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
        candidates = compose_candidates(
            arrival.proposition, kind, scope, cycle.kinds, self._policy, linked=linked
        )
        questions = build_questions(kind, candidates, cycle.kinds, self._policy)
        if not questions:
            return None
        cut = count_cut_candidates(kind, candidates, cycle.kinds, self._policy)
        return RelationQueryDto(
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
        history: Sequence[RelationEventVo],
        added: Sequence[RelationEventVo],
        edge: RelationEdgeVo,
        evidence: str,
    ) -> tuple[RelationEventVo, ...]:
        return propose_relation(_context(cycle, history, added), edge, evidence, self._policy)

    def _recheck(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEventVo],
        added: Sequence[RelationEventVo],
        edges: Sequence[RelationEdgeVo],
    ) -> list[RelationEventVo]:
        context = _context(cycle, history, added)
        return [
            context.event(RelationEventType.FLAGGED, edge, reason="PAIR_OVERLAP") for edge in edges
        ]

    def _hold(
        self,
        cycle: RelationCycle,
        history: Sequence[RelationEventVo],
        added: Sequence[RelationEventVo],
        edge: RelationEdgeVo,
        evidence: str,
    ) -> list[RelationEventVo]:
        """겹침을 정하지 못한 관계는 제안하되 곧바로 재확인으로 보냅니다."""
        context = _context(cycle, history, added)
        events = list(propose_relation(context, edge, evidence, self._policy))
        if any(event.type is RelationEventType.ASSERTED for event in events):
            events.append(context.event(RelationEventType.FLAGGED, edge, reason="PAIR_REVIEW"))
        return events


def _count(
    judged: Sequence[JudgedArrival], round_: RelationRound, refused: tuple[str, ...]
) -> RelationCountsDto:
    failures = tuple(item.failure for item in judged if item.failure is not None)
    return RelationCountsDto(
        judged=sum(item.query is not None for item in judged),
        failed=len(failures),
        deferred=round_.cycle.deferred,
        questions=sum(item.questions for item in judged),
        truncated_questions=sum(item.truncated_questions for item in judged),
        failure_types=failures,
        ledger_rejections=refused,
        dropped_history=round_.dropped,
    )


def _context(
    cycle: RelationCycle, history: Sequence[RelationEventVo], added: Sequence[RelationEventVo]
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


def _linked_to(proposition: str, context: RelationContext) -> frozenset[str]:
    """열린 관계로 이 명제와 이어진 명제입니다. 방향은 보지 않습니다."""
    return frozenset(
        edge.target if edge.source == proposition else edge.source
        for edge, state in context.states.items()
        if proposition in (edge.source, edge.target) and not state.status.is_closed()
    )


def _drop_linked_back(resolved: ResolvedAnswers, linked: frozenset[str]) -> ResolvedAnswers:
    """반대 방향으로 이미 이어진 도착을 가리킨 답(보류로 갈 답 포함)을 버린 사유로 옮깁니다."""
    edges: list[RelationEdgeVo] = []
    rejections: list[AnswerRejection] = []
    for edge in resolved.edges:
        if edge.target in linked:
            rejections.append(
                AnswerRejection(RejectionReason.ALREADY_LINKED, edge.kind, edge.target)
            )
        else:
            edges.append(edge)
    for item in resolved.rejections:
        if item.reason is RejectionReason.PAIR_REVIEW and item.target in linked:
            item = AnswerRejection(RejectionReason.ALREADY_LINKED, item.relation, item.target)
        rejections.append(item)
    return ResolvedAnswers(tuple(edges), tuple(rejections), resolved.recheck)


def _held_for_review(source: str, rejections: Sequence[AnswerRejection]) -> list[RelationEdgeVo]:
    return [
        RelationEdgeVo(source, rejection.target, rejection.relation)
        for rejection in rejections
        if rejection.reason is RejectionReason.PAIR_REVIEW and rejection.target is not None
    ]

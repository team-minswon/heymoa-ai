"""이미 있는 관계를 다시 판정합니다. 재확인 대기를 소화하거나 회의 끝에 전사 전체로 다시 봅니다.

관계 하나를 후보 하나짜리 질문으로 다시 물어, 그 후보를 고르면 유지로 봅니다. 새 관계는 여기서
만들지 않습니다(D8). 사람이 승인한 관계는 AI가 다르게 볼 때만 차이를 남깁니다(D4).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.relations import RelationQueryDto, RelationQuestionDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.relations import RelationEventRepository, RelationJudge
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.lifecycle import (
    RelationContext,
    rejected_evidence,
    rejudge_relation,
)
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationEventVo,
    RelationStateVo,
    fold_relation_events,
)

__all__ = ["RejudgeOutcome", "RejudgeRequest", "RelationRejudgeService"]


@dataclass(frozen=True, slots=True)
class RejudgeRequest:
    note_id: Tsid
    kinds: Mapping[str, ProposalKind]
    revisions: Mapping[str, int]
    contents: Mapping[str, str]
    context: Sequence[str]
    """판정에 보여 줄 전사 줄입니다. 회의 끝이면 전사 전체입니다."""
    language: Language = Language.KO
    """회의 언어입니다. 원장에 싣는 관계 라벨을 고릅니다. 실시간 snapshot 처럼 없으면 한국어입니다."""

    def __post_init__(self) -> None:
        if missing := set(self.kinds) - set(self.revisions):
            raise ValueError(f"판이 없는 명제가 있습니다: {sorted(missing)}")


@dataclass(frozen=True, slots=True)
class RejudgeOutcome:
    events: tuple[RelationEventVo, ...]
    judged: int


class RelationRejudgeService:
    def __init__(
        self, ledger: RelationEventRepository, judge: RelationJudge, policy: RelationPolicy
    ):
        self._ledger = ledger
        self._judge = judge
        self._policy = policy

    async def rejudge_flagged(self, request: RejudgeRequest) -> RejudgeOutcome:
        """재확인 표시가 켜진 열린 관계만 다시 판정합니다."""
        return await self._rejudge(request, lambda state: state.needs_recheck)

    async def rejudge_meeting(self, request: RejudgeRequest) -> RejudgeOutcome:
        """회의 끝에 열린 관계 전부를 전사 전체로 다시 판정합니다."""
        return await self._rejudge(request, lambda state: True)

    async def _rejudge(
        self, request: RejudgeRequest, selects: Callable[[RelationStateVo], bool]
    ) -> RejudgeOutcome:
        history = await self._ledger.find_all_by_note_id(request.note_id)
        states = fold_relation_events(history)
        context = RelationContext(
            states, request.kinds, request.revisions, rejected_evidence(history)
        )
        targets = [
            edge
            for edge, state in states.items()
            if not state.status.is_closed() and selects(state) and _is_present(edge, request)
        ]
        added: list[RelationEventVo] = []
        for edge in targets:
            keep = await self._keeps(request, edge)
            if states[edge].human_decided and keep:
                continue
            added.append(rejudge_relation(context, edge, keep))
        if added:
            await self._ledger.save_all(request.note_id, new_tsid(), added, request.language)
        return RejudgeOutcome(tuple(added), len(targets))

    async def _keeps(self, request: RejudgeRequest, edge: RelationEdgeVo) -> bool:
        question = RelationQuestionDto(edge.kind, self._policy.rule(edge.kind), (edge.target,))
        query = RelationQueryDto(
            request.note_id,
            request.kinds[edge.source],
            request.contents[edge.source],
            "",
            request.context,
            (question,),
            request.contents,
        )
        answers = await self._judge.judge_relations(query)
        return 1 in answers.get(edge.kind, ())


def _is_present(edge: RelationEdgeVo, request: RejudgeRequest) -> bool:
    """두 끝점이 지금 있는 명제일 때만 묻습니다. 사라진 끝점은 끝점 반응이 무효로 만듭니다."""
    return edge.source in request.kinds and edge.target in request.kinds

from collections.abc import Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationJudge
from heymoa.application.services.relations.relation_rejudge_service import (
    RejudgeRequest,
    RelationRejudgeService,
)
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.relations import FakeRelationLedger

_NOTE = Tsid(1)
_KINDS = {
    "insight": ProposalKind.INSIGHT,
    "decision": ProposalKind.DECISION,
    "action": ProposalKind.ACTION_ITEM,
}
_CONTENTS = {"insight": "느립니다", "decision": "바꿉니다", "action": "교체"}
_SUPPORTS = RelationEdgeVo("insight", "decision", "SUPPORTS")
_IMPLEMENTS = RelationEdgeVo("action", "decision", "IMPLEMENTS")


class _Judge(RelationJudge):
    def __init__(self, keep: bool) -> None:
        self._keep = keep
        self.queries: list[RelationQueryDto] = []

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        self.queries.append(query)
        return {query.questions[0].relation: [1] if self._keep else []}


def _ai(type_: RelationEventType, edge: RelationEdgeVo) -> RelationEventVo:
    return RelationEventVo(type_, edge, Actor.AI, 1, 1, "u0")


def _request(kinds: Mapping[str, ProposalKind] = _KINDS) -> RejudgeRequest:
    return RejudgeRequest(_NOTE, kinds, dict.fromkeys(kinds, 1), _CONTENTS, ("전사",))


async def test_재확인_관계가_유지되지_않으면_무효로_남깁니다() -> None:
    ledger = FakeRelationLedger(
        [_ai(RelationEventType.ASSERTED, _SUPPORTS), _ai(RelationEventType.FLAGGED, _SUPPORTS)]
    )
    await RelationRejudgeService(ledger, _Judge(False), load_policies().relations).rejudge_flagged(
        _request()
    )
    assert fold_relation_events(ledger.events)[_SUPPORTS].status is RelationStatus.INVALID


async def test_재확인_대기만_소화할_때는_표시_없는_관계를_묻지_않습니다() -> None:
    ledger = FakeRelationLedger(
        [
            _ai(RelationEventType.ASSERTED, _SUPPORTS),
            _ai(RelationEventType.ASSERTED, _IMPLEMENTS),
            _ai(RelationEventType.FLAGGED, _SUPPORTS),
        ]
    )
    judge = _Judge(True)
    await RelationRejudgeService(ledger, judge, load_policies().relations).rejudge_flagged(
        _request()
    )
    assert [query.content for query in judge.queries] == ["느립니다"]


async def test_회의_끝에는_열린_관계를_전부_묻습니다() -> None:
    ledger = FakeRelationLedger(
        [_ai(RelationEventType.ASSERTED, _SUPPORTS), _ai(RelationEventType.ASSERTED, _IMPLEMENTS)]
    )
    judge = _Judge(True)
    await RelationRejudgeService(ledger, judge, load_policies().relations).rejudge_meeting(
        _request()
    )
    assert len(judge.queries) == 2


async def test_승인된_관계를_AI도_유지하면_차이를_남기지_않습니다() -> None:
    approved = RelationEventVo(RelationEventType.APPROVED, _SUPPORTS, Actor.USER, 1, 1)
    ledger = FakeRelationLedger([_ai(RelationEventType.ASSERTED, _SUPPORTS), approved])
    await RelationRejudgeService(ledger, _Judge(True), load_policies().relations).rejudge_meeting(
        _request()
    )
    assert len(ledger.events) == 2


async def test_승인된_관계를_AI가_다르게_보면_상태는_두고_차이만_남깁니다() -> None:
    approved = RelationEventVo(RelationEventType.APPROVED, _SUPPORTS, Actor.USER, 1, 1)
    ledger = FakeRelationLedger([_ai(RelationEventType.ASSERTED, _SUPPORTS), approved])
    await RelationRejudgeService(ledger, _Judge(False), load_policies().relations).rejudge_meeting(
        _request()
    )
    assert (ledger.events[-1].type, fold_relation_events(ledger.events)[_SUPPORTS].status) == (
        RelationEventType.DIFF_FOR_REVIEW,
        RelationStatus.APPROVED,
    )


async def test_끝점이_사라진_관계는_묻지_않습니다() -> None:
    ledger = FakeRelationLedger([_ai(RelationEventType.ASSERTED, _SUPPORTS)])
    judge = _Judge(True)
    kinds = {key: value for key, value in _KINDS.items() if key != "decision"}
    await RelationRejudgeService(ledger, judge, load_policies().relations).rejudge_meeting(
        _request(kinds)
    )
    assert judge.queries == []


async def test_영어_회의의_재판정_사건은_영어로_원장에_보냅니다() -> None:
    ledger = FakeRelationLedger(
        [_ai(RelationEventType.ASSERTED, _SUPPORTS), _ai(RelationEventType.FLAGGED, _SUPPORTS)]
    )
    await RelationRejudgeService(ledger, _Judge(True), load_policies().relations).rejudge_flagged(
        replace(_request(), language=Language.EN)
    )
    assert ledger.languages == [Language.EN]

"""회의 뒤 관계 다듬기 그래프가 원장·호출 실패를 그 자리에서 멈추는지 봅니다.

fixture 의 라벨: I1 이슈, D1 결정, T1·T2·T3 할 일, D2 철회된 결정, Q1 해결된 질문.
"""

import asyncio

from tests.doubles.relations import FakeRelationLedger

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.refinement import (
    LinkDraftsDto,
    LinkInputDto,
    LinkPurpose,
    RefinedRelationsDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationEventRepository, RelationLedgerError
from heymoa.application.services.meeting_analysis.references import resolve_label
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationEventVo,
    RelationStateVo,
    RelationStatus,
)
from heymoa.infrastructure.agent.analysis.relation_refinement_graph import LangGraphRelationRefiner
from heymoa.infrastructure.policies.loading import load_policies

POLICIES = load_policies()
LIMITS = POLICIES.meeting_analysis.relation_refinement


class Silent:
    """모든 호출에 부모를 하나도 정하지 않습니다. `stall` 목적의 호출은 끝나지 않습니다."""

    def __init__(self, stall: LinkPurpose | None = None) -> None:
        self._stall = stall

    async def link_relations(self, inputs: LinkInputDto, run_id: Tsid) -> LinkDraftsDto:
        if inputs.purpose is self._stall:
            await asyncio.Event().wait()
        return LinkDraftsDto((), ())


class BrokenLedger(FakeRelationLedger):
    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        raise RelationLedgerError


class StatesLedger(FakeRelationLedger):
    """접은 현재 상태를 그대로 돌려줍니다. 이력 접기는 원장 테스트의 몫입니다."""

    def __init__(self, states: dict[RelationEdgeVo, RelationStateVo]) -> None:
        super().__init__()
        self._states = states

    async def find_states_by_note_id(self, note_id: Tsid) -> dict[RelationEdgeVo, RelationStateVo]:
        return self._states


def ref(meeting: MeetingInputDto, label: str) -> ProposalReferenceDto:
    return resolve_label(meeting, label)


async def refine(
    meeting: MeetingInputDto,
    ledger: RelationEventRepository | None,
    generator: Silent | None = None,
    *,
    seconds: float = LIMITS.unit_timeout_seconds,
) -> RefinedRelationsDto:
    refiner = LangGraphRelationRefiner(
        generator or Silent(),
        POLICIES.relations,
        LIMITS.model_copy(update={"unit_timeout_seconds": seconds}),
        ledger,
    )
    return await refiner.refine_relations(meeting, Tsid(401))


async def test_원장을_못_읽어도_다듬기는_서고_보고에_남습니다(meeting: MeetingInputDto) -> None:
    refined = await refine(meeting, BrokenLedger())
    assert refined.report.ledger_failed is True


async def test_원장이_비면_원장_없이_돈_것과_같은_호출로_다듬습니다(
    meeting: MeetingInputDto,
) -> None:
    empty = await refine(meeting, FakeRelationLedger())
    assert empty == await refine(meeting, None)


async def test_덩어리_다듬기가_시간을_넘기면_그_덩어리만_초안을_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    """T1→D1 덩어리 다듬기만 끝나지 않고, 혼자인 명제 잇기와 대표끼리 잇기는 답합니다."""
    edge = RelationEdgeVo(str(ref(meeting, "T1").id), str(ref(meeting, "D1").id), "IMPLEMENTS")
    ledger = StatesLedger(
        {edge: RelationStateVo(edge, RelationStatus.PROPOSED, False, False, 1, 1)}
    )
    refined = await refine(meeting, ledger, Silent(stall=LinkPurpose.REFINE), seconds=0.05)
    assert (
        [(r.source, r.target) for r in refined.relations],
        refined.report.failures,
    ) == ([(ref(meeting, "T1"), ref(meeting, "D1"))], (UnitFailure.TIMEOUT,))


async def test_다듬기_한_판의_단계_시간을_노드_이름으로_한_번_넘깁니다(
    meeting: MeetingInputDto,
) -> None:
    reports: list[tuple[str, ...]] = []
    refiner = LangGraphRelationRefiner(
        Silent(),
        POLICIES.relations,
        LIMITS,
        None,
        report_steps=lambda _run, seconds: reports.append(tuple(seconds)),
    )
    await refiner.refine_relations(meeting, Tsid(401))
    assert reports == [("inherit", "plan", "link", "assemble")]

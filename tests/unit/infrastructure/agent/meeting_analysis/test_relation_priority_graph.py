"""같은 회의 묶음의 완료·실패 순서가 관계 선택을 뒤집지 않는지 확인합니다."""

import anyio
import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    FailingJudge,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_within_relation_graph import _meeting

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import LinkAnswerDraftDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


@pytest.mark.parametrize("strong_first", [False, True])
@pytest.mark.parametrize("strong_fails", [False, True])
async def test_먼_취소와_가까운_이어짐을_모든_묶음의_완료_뒤에_고릅니다(
    meeting: MeetingInputDto, strong_first: bool, strong_fails: bool
) -> None:
    strong_done, weak_done = anyio.Event(), anyio.Event()

    class Judge(FailingJudge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            (pair,) = inputs.pairs
            answers = dict.fromkeys(LinkCondition, LinkAnswer.NO)
            if pair.source.reference.id == Tsid(3):
                strong = pair.target.reference.id == Tsid(1)
                if strong_first and not strong:
                    await strong_done.wait()
                if not strong_first and strong:
                    await weak_done.wait()
                (strong_done if strong else weak_done).set()
                if strong and strong_fails:
                    raise RuntimeError("먼 취소 묶음의 실패")
                answers |= {
                    LinkCondition.SAME_TARGET: LinkAnswer.YES,
                    LinkCondition.TEAM_DECIDED: LinkAnswer.YES,
                    LinkCondition.CONTINUES: LinkAnswer.YES,
                    LinkCondition.CANCELS: LinkAnswer.YES if strong else LinkAnswer.NO,
                    LinkCondition.INCOMPATIBLE: LinkAnswer.YES if strong else LinkAnswer.NO,
                }
            return (
                LinkAnswerDraftDto(0, answers, "대안 없는 철회 또는 같은 대상의 후속 논의입니다."),
            )

    linker = LangGraphMeetingLinker(
        Judge(), Embedder(), POLICY.model_copy(update={"pair_batch": 1}), 4
    )
    with anyio.fail_after(2):
        report = await linker.analyze_meetings(_meeting(meeting), Tsid(90))

    assert (
        [(link.source.id, link.target.id, link.fate) for link in report.links],
        report.failed,
        report.checked,
    ) == (
        [(Tsid(3), Tsid(2), LinkFate.SUCCEEDS)]
        if strong_fails
        else [(Tsid(3), Tsid(1), LinkFate.CANCELS)],
        int(strong_fails),
        2 if strong_fails else 3,
    )

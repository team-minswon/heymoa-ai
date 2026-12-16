import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    FailingJudge,
    _with_prior,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_within_relation_graph import (
    Judge,
    _meeting,
)

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


class EmptyJudge(Judge):
    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        return ()


@pytest.mark.parametrize(
    ("judge", "expected"),
    [(Judge, (2, 1, 0, 1)), (EmptyJudge, (0, 1, 0, 1)), (FailingJudge, (0, 0, 1, 0))],
)
async def test_실제_판정의_정상_빈_결과와_전체_실패를_구분합니다(
    meeting: MeetingInputDto,
    judge: type[FailingJudge],
    expected: tuple[int, int, int, int],
) -> None:
    linker = LangGraphMeetingLinker(judge(), Embedder(), POLICY, 4)
    result = await linker.analyze_meetings(_meeting(meeting), Tsid(1))

    assert (len(result.links), result.completed, result.failed, result.checked) == expected


async def test_실행할_후보가_없으면_실패나_판정_성공으로_세지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    linker = LangGraphMeetingLinker(FailingJudge(), Embedder(), POLICY, 4)
    result = await linker.analyze_meetings(_meeting(meeting, 1), Tsid(1))

    assert (result.links, result.completed, result.failed, result.checked) == ((), 0, 0, 0)


async def test_검증_전체_실패를_후보_호출의_성공으로_숨기지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    class VerifyDown(FailingJudge):
        async def propose_links(
            self, inputs: LinkCandidateInputDto, run_id: Tsid
        ) -> tuple[LinkHypothesisDraftDto, ...]:
            return (LinkHypothesisDraftDto(0, 0, LinkFate.SUCCEEDS, "같은 대상입니다."),)

    linker = LangGraphMeetingLinker(VerifyDown(), Embedder(), POLICY, 4)
    result = await linker.analyze_meetings(_with_prior(_meeting(meeting, 1)), Tsid(1))

    assert (result.links, result.completed, result.failed, result.checked) == ((), 1, 1, 0)


async def test_한_묶음이_실패해도_끝난_검증과_관계를_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    class PartialJudge(Judge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            if inputs.pairs[0].source.reference.id == Tsid(2):
                raise RuntimeError("한 묶음 실패")
            return await super().judge_pairs(inputs, run_id)

    linker = LangGraphMeetingLinker(
        PartialJudge(), Embedder(), POLICY.model_copy(update={"pair_batch": 1}), 4
    )
    result = await linker.analyze_meetings(_meeting(meeting), Tsid(1))

    assert (
        [(link.source.id, link.target.id) for link in result.links],
        result.completed,
        result.failed,
        result.checked,
    ) == ([(Tsid(3), Tsid(2))], 2, 1, 2)

import asyncio
from collections.abc import Sequence
from dataclasses import replace

import anyio
import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    FailingJudge,
    _with_prior,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.meeting_links import LinkAnswerDraftDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.proposal_pairs import (
    within_pair_batches,
)
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


def _meeting(base: MeetingInputDto, count: int = 3) -> MeetingInputDto:
    proposals = tuple(
        MeetingProposalDto(
            ProposalReferenceDto(Tsid(n), 1),
            ProposalKind.DECISION,
            "캐시 도입 방식을 정합니다.",
            ProposalStatus.OPEN,
            None,
            (OriginalCitationDto(Tsid(700 + n), CitationRole.SUPPORTS),),
        )
        for n in range(1, count + 1)
    )
    utterances = tuple(
        MeetingUtteranceDto(Tsid(700 + n), n, "캐시 방식을 결정하겠습니다.", None, n * 1000)
        for n in range(1, count + 1)
    )
    return replace(base, proposals=proposals, utterances=utterances, prior_notes=())


class Judge(FailingJudge):
    def __init__(self) -> None:
        self.started = anyio.Event()
        self.calls: list[RelationPairsDto] = []

    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        self.calls.append(inputs)
        self.started.set()
        return tuple(
            LinkAnswerDraftDto(
                n, dict.fromkeys(LinkCondition, LinkAnswer.YES), "명시적으로 바꿉니다."
            )
            for n in range(len(inputs.pairs))
        )


def test_회의_전체의_앞_명제_중_글자_상위_넷을_열두_쌍씩_묶습니다(meeting: MeetingInputDto) -> None:
    inputs = _meeting(meeting, 8)
    batches = within_pair_batches(inputs, POLICY)
    targets = [
        pair.target.reference.id
        for batch in batches
        for pair in batch.pairs
        if pair.source.reference.id == Tsid(8)
    ]

    assert (targets, [len(batch.pairs) for batch in batches]) == (
        [Tsid(7), Tsid(6), Tsid(5), Tsid(4)],
        [12, 10],
    )


async def test_첫_회의도_안건_확정_없이_뒤_명제마다_최근_앞_하나를_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    inputs = _meeting(meeting)
    model = Model(
        {
            "answers": [
                {
                    "h": f"H{n}",
                    "same_target": "예",
                    "team_decided": "예",
                    "incompatible": "예",
                    "replaces": "예",
                    "cancels": "아니오",
                    "closed": "아니오",
                    "continues": "예",
                    "reason": "명시적으로 바꿉니다.",
                }
                for n in range(1, 4)
            ]
        }
    )
    linker = LangGraphMeetingLinker(build(model).links, Embedder(), POLICY, 4)
    result = await linker.analyze_meetings(inputs, Tsid(90))

    assert [(link.source.id, link.target.id, link.fate) for link in result.links] == [
        (Tsid(2), Tsid(1), LinkFate.SUPERSEDES),
        (Tsid(3), Tsid(2), LinkFate.SUPERSEDES),
    ]


async def test_회의_안_쌍_판정은_이전_회의_임베딩을_기다리지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    judge = Judge()

    class BlockingEmbedder(Embedder):
        async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
            await judge.started.wait()
            return await super().embed_texts(texts)

    linker = LangGraphMeetingLinker(judge, BlockingEmbedder(), POLICY, 4)
    with anyio.fail_after(2):
        result = await linker.analyze_meetings(_with_prior(_meeting(meeting)), Tsid(90))

    assert len(result.links) == 2


async def test_쌍_묶음들이_앞선_묶음의_완료를_기다리지_않고_시작합니다(
    meeting: MeetingInputDto,
) -> None:
    released = anyio.Event()

    class ParallelJudge(Judge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            answers = await super().judge_pairs(inputs, run_id)
            if len(self.calls) >= 2:
                released.set()
            await released.wait()
            return answers

    linker = LangGraphMeetingLinker(
        ParallelJudge(), Embedder(), POLICY.model_copy(update={"pair_batch": 1}), 4
    )
    with anyio.fail_after(2):
        result = await linker.analyze_meetings(_meeting(meeting), Tsid(90))

    assert len(result.links) == 2


async def test_한_쌍_묶음의_실패가_다른_묶음의_관계를_없애지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    class PartialJudge(Judge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            if inputs.pairs[0].source.reference.id == Tsid(2):
                raise RuntimeError("한 묶음 실패")
            return await super().judge_pairs(inputs, run_id)

    stages: list[str] = []
    linker = LangGraphMeetingLinker(
        PartialJudge(), Embedder(), POLICY.model_copy(update={"pair_batch": 1}), 4, stages.append
    )
    result = await linker.analyze_meetings(_meeting(meeting), Tsid(90))

    assert ([(link.source.id, link.target.id) for link in result.links], stages) == (
        [(Tsid(3), Tsid(2))],
        ["relation_pairs"],
    )


async def test_실제_완료_업무를_쌍_양쪽에서_빼고_다른_관계를_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    inputs = _meeting(meeting)
    first, task, last = inputs.proposals
    inputs = replace(
        inputs,
        proposals=(
            first,
            replace(task, kind=ProposalKind.ACTION_ITEM, task_status=TaskStatus.COMPLETED),
            last,
        ),
    )
    result = await LangGraphMeetingLinker(Judge(), Embedder(), POLICY, 4).analyze_meetings(
        inputs, Tsid(90)
    )

    assert [(link.source.id, link.target.id) for link in result.links] == [(Tsid(3), Tsid(1))]


async def test_쌍_판정_취소는_빈_관계나_묶인_예외로_바꾸지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    judge = Judge()

    class BlockingJudge(Judge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            judge.started.set()
            await anyio.sleep_forever()
            return ()

    stages: list[str] = []
    linker = LangGraphMeetingLinker(BlockingJudge(), Embedder(), POLICY, 4, stages.append)
    task = asyncio.create_task(linker.analyze_meetings(_meeting(meeting), Tsid(90)))
    with anyio.fail_after(2):
        await judge.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert stages == []

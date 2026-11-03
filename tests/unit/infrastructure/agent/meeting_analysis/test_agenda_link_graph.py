import asyncio
from collections.abc import Sequence
from dataclasses import replace

import anyio
import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    FailingJudge,
    _agendas,
    _with_prior,
)

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


def two_agendas(inputs: MeetingInputDto) -> Agendas:
    agendas = _agendas(inputs)
    (segment,) = agendas.segments
    return replace(
        agendas,
        segments=(
            replace(segment, ref="a", proposals=segment.proposals[:1]),
            replace(segment, ref="b", proposals=segment.proposals[1:]),
        ),
    )


class Judge(FailingJudge):
    def __init__(self) -> None:
        self.within_done = anyio.Event()
        self.calls: list[AgendaLinkInputDto] = []

    async def link_agendas(
        self,
        inputs: AgendaLinkInputDto,
        run_id: Tsid,
    ) -> tuple[AgendaLinkDraftDto, ...]:
        self.calls.append(inputs)
        if inputs.heres[0].sketch.meeting_order == inputs.pool[0].meeting_order:
            self.within_done.set()
        return tuple(
            AgendaLinkDraftDto(here, candidate, True)
            for here, item in enumerate(inputs.heres)
            for candidate in item.candidates
        )


async def test_안팎_안건_연결이_동시에_차단돼도_차단_오류를_보존합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    barrier = asyncio.Barrier(2)

    class BlockedJudge(Judge):
        async def link_agendas(
            self, inputs: AgendaLinkInputDto, run_id: Tsid
        ) -> tuple[AgendaLinkDraftDto, ...]:
            await barrier.wait()
            raise MeetingModelBlockedError("provider 차단")

    inputs = _with_prior(structured_meeting)
    linker = LangGraphMeetingLinker(BlockedJudge(), Embedder(), POLICY, 4)
    async with asyncio.timeout(2):
        with pytest.raises(MeetingModelBlockedError):
            await linker.link_agendas(inputs, two_agendas(inputs), Tsid(1))


async def test_첫_회의에서도_같은_회의의_앞_안건_ref로_연결합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    judge = Judge()
    linker = LangGraphMeetingLinker(judge, Embedder(), POLICY, 4)
    links = await linker.link_agendas(structured_meeting, two_agendas(structured_meeting), Tsid(1))

    assert [(link.source_ref, link.target_ref) for link in links] == [("b", "a")]


async def test_회의_안_판정은_밖의_임베딩을_기다리지_않습니다(
    structured_meeting: MeetingInputDto,
) -> None:
    judge = Judge()

    class BlockingEmbedder(Embedder):
        async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
            await judge.within_done.wait()
            return await super().embed_texts(texts)

    inputs = _with_prior(structured_meeting)
    linker = LangGraphMeetingLinker(judge, BlockingEmbedder(), POLICY, 4)
    with anyio.fail_after(2):
        links = await linker.link_agendas(inputs, two_agendas(inputs), Tsid(1))

    assert [(link.source_ref, link.target_ref, link.target_agenda_id) for link in links] == [
        ("a", None, Tsid(950)),
        ("b", "a", None),
    ]


async def test_밖의_임베딩_실패가_회의_안_판정을_없애지_않습니다(
    structured_meeting: MeetingInputDto,
) -> None:
    inputs = _with_prior(structured_meeting)
    stages: list[str] = []
    linker = LangGraphMeetingLinker(Judge(), Embedder(fails=True), POLICY, 4, stages.append)
    links = await linker.link_agendas(inputs, two_agendas(inputs), Tsid(1))

    assert ([(link.source_ref, link.target_ref) for link in links], stages) == (
        [("b", "a")],
        ["agenda_embedding"],
    )


async def test_판정_하나의_실패가_다른_범위의_결과를_없애지_않습니다(
    structured_meeting: MeetingInputDto,
) -> None:
    class OutsideFailingJudge(Judge):
        async def link_agendas(
            self,
            inputs: AgendaLinkInputDto,
            run_id: Tsid,
        ) -> tuple[AgendaLinkDraftDto, ...]:
            if inputs.heres[0].sketch.meeting_order != inputs.pool[0].meeting_order:
                raise RuntimeError("밖 판정 실패")
            return await super().link_agendas(inputs, run_id)

    inputs = _with_prior(structured_meeting)
    stages: list[str] = []
    linker = LangGraphMeetingLinker(OutsideFailingJudge(), Embedder(), POLICY, 4, stages.append)
    links = await linker.link_agendas(inputs, two_agendas(inputs), Tsid(1))

    assert ([(link.source_ref, link.target_ref) for link in links], stages) == (
        [("b", "a")],
        ["agenda_link"],
    )


async def test_잘못된_임베딩_응답도_실패로_세고_회의_안_판정을_보존합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    class MissingEmbedder(Embedder):
        async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
            return ()

    inputs = _with_prior(structured_meeting)
    stages: list[str] = []
    linker = LangGraphMeetingLinker(Judge(), MissingEmbedder(), POLICY, 4, stages.append)
    links = await linker.link_agendas(inputs, two_agendas(inputs), Tsid(1))

    assert (len(links), stages) == (1, ["agenda_embedding"])


async def test_호출_취소는_빈_연결로_바꾸지_않습니다(
    structured_meeting: MeetingInputDto,
) -> None:
    started = anyio.Event()

    class CancellingJudge(Judge):
        async def link_agendas(
            self,
            inputs: AgendaLinkInputDto,
            run_id: Tsid,
        ) -> tuple[AgendaLinkDraftDto, ...]:
            started.set()
            await anyio.sleep_forever()
            return ()

    stages: list[str] = []
    linker = LangGraphMeetingLinker(CancellingJudge(), Embedder(), POLICY, 4, stages.append)
    task = asyncio.create_task(
        linker.link_agendas(structured_meeting, two_agendas(structured_meeting), Tsid(1))
    )
    with anyio.fail_after(2):
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def three_agendas(inputs: MeetingInputDto) -> Agendas:
    agendas = _agendas(inputs)
    (segment,) = agendas.segments
    return replace(
        agendas,
        segments=tuple(
            replace(segment, ref=ref, proposals=(segment.proposals[index],))
            for index, ref in enumerate(("b", "c", "e"))
        ),
    )


def earlier_drafts(inputs: AgendaLinkInputDto) -> tuple[AgendaLinkDraftDto, ...]:
    return tuple(
        AgendaLinkDraftDto(
            here,
            candidate,
            item.sketch.meeting_order != inputs.pool[candidate].meeting_order,
            item.sketch.meeting_order == inputs.pool[candidate].meeting_order,
        )
        for here, item in enumerate(inputs.heres)
        for candidate in item.candidates
    )


@pytest.mark.parametrize("delayed_scope", ["within", "outside"])
async def test_안팎_판정_완료순서와_무관하게_최신_이른_단계_ref로_사슬을_잇습니다(
    structured_meeting: MeetingInputDto, delayed_scope: str
) -> None:
    release = anyio.Event()

    class ReorderedJudge(FailingJudge):
        async def link_agendas(
            self, inputs: AgendaLinkInputDto, run_id: Tsid
        ) -> tuple[AgendaLinkDraftDto, ...]:
            scope = (
                "within"
                if inputs.heres[0].sketch.meeting_order == inputs.pool[0].meeting_order
                else "outside"
            )
            if scope == delayed_scope:
                await release.wait()
            else:
                release.set()
            return earlier_drafts(inputs)

    inputs = _with_prior(structured_meeting)
    linker = LangGraphMeetingLinker(ReorderedJudge(), Embedder(), POLICY, 4)
    with anyio.fail_after(2):
        links = await linker.link_agendas(inputs, three_agendas(inputs), Tsid(1))
    assert [
        (link.source_ref, link.target_ref, link.target_agenda_id, link.target_note_id)
        for link in links
    ] == [
        ("b", None, Tsid(950), Tsid(970)),
        ("c", "b", None, inputs.note_id),
        ("e", "c", None, inputs.note_id),
    ]


async def test_회의_안_한_묶음이_실패해도_다른_묶음의_최신_이른_단계를_보존합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    class FailedMiddleJudge(FailingJudge):
        async def link_agendas(
            self, inputs: AgendaLinkInputDto, run_id: Tsid
        ) -> tuple[AgendaLinkDraftDto, ...]:
            if (
                inputs.heres[0].sketch.ordinal == 2
                and inputs.heres[0].sketch.meeting_order == inputs.pool[0].meeting_order
            ):
                raise RuntimeError("두 번째 안건의 회의 안 판정 실패")
            return earlier_drafts(inputs)

    inputs = _with_prior(structured_meeting)
    failures: list[str] = []
    policy = POLICY.model_copy(update={"agenda_batch": 1})
    linker = LangGraphMeetingLinker(FailedMiddleJudge(), Embedder(), policy, 4, failures.append)
    links = await linker.link_agendas(inputs, three_agendas(inputs), Tsid(1))
    assert (
        [(link.source_ref, link.target_ref, link.target_agenda_id) for link in links],
        failures,
    ) == (
        [("b", None, Tsid(950)), ("c", None, Tsid(950)), ("e", "c", None)],
        ["agenda_link"],
    )

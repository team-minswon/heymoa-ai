"""안건별 Send 병렬 실행과 해석 뒤 정리, 실패 격리·취소를 실제 그래프로 확인합니다."""

import asyncio
from dataclasses import replace

import anyio
import anyio.lowlevel
import pytest
from tests.unit.infrastructure.agent.meeting_analysis.agenda_fixtures import (
    POLICY,
    TWO_AGENDAS,
    Generator,
    Settler,
    decisions,
    meeting,
    ref,
    summarize,
    summarizer,
)

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto, UnitFailure
from heymoa.application.dto.meeting_analysis.prose import AgendaProseDraftDto
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError


@pytest.mark.parametrize("stage", ["reading", "overview", "settlement"])
async def test_제공사_차단은_빈_요약으로_바꾸지_않고_전파합니다(stage: str) -> None:
    blocked = MeetingModelBlockedError("provider 차단")
    generator = Generator()
    if stage == "reading":
        generator.reading = blocked
    elif stage == "overview":
        generator.overview = blocked
    settler = Settler(blocked) if stage == "settlement" else Settler()
    with pytest.raises(MeetingModelBlockedError):
        await summarize(decisions(3), generator, settler=settler)


async def test_안건_요약과_정리를_만들고_옛_칸은_비웁니다() -> None:
    outcome = await summarize(decisions(6), Generator(), settler=Settler(TWO_AGENDAS))
    result = outcome.result

    assert (
        result.headline,
        result.abstract,
        result.decisions,
        [(s.summary, s.description, s.conclusions, s.open_items) for s in result.sections],
    ) == (
        "회의 제목",
        "회의 내용을 정리합니다.",
        (),
        [("핵심 요약입니다.", (), (), ()), ("핵심 요약입니다.", (), (), ())],
    )


async def test_긴_안건도_조각으로_나누지_않고_한_번_해석합니다() -> None:
    generator = Generator()
    await summarize(decisions(30), generator)

    assert [len(call.proposals) for call in generator.readings] == [30]


async def test_해석을_병렬로_모은_뒤_정리를_한_번_호출합니다() -> None:
    generator = Generator(pause=0.01, slow=frozenset({0}))
    await summarize(decisions(6), generator, settler=Settler(TWO_AGENDAS))

    assert (generator.peak, generator.finished_before_overview, len(generator.overviews)) == (
        2,
        (1, 0),
        1,
    )


async def test_역순으로_끝난_해석도_확정_안건_순서를_유지합니다() -> None:
    def reading(inputs: AgendaReadingInputDto) -> AgendaProseDraftDto:
        text = (
            "첫 안건의 핵심입니다."
            if inputs.proposals[0].reference == ref(1)
            else "둘째 안건의 핵심입니다."
        )
        return AgendaProseDraftDto("해석 제목", text, (1,))

    generator = Generator(reading=reading, pause=0.01, slow=frozenset({0}))
    result = await summarize(decisions(6), generator, settler=Settler(TWO_AGENDAS))

    assert [section.summary for section in result.result.sections] == [
        "첫 안건의 핵심입니다.",
        "둘째 안건의 핵심입니다.",
    ]


async def test_동시_해석은_정책_상한을_넘지_않습니다() -> None:
    generator = Generator(pause=0.01)
    groups = tuple((f"안건 {n}", (n,)) for n in range(1, 7))
    await summarize(
        decisions(6),
        generator,
        POLICY.model_copy(update={"max_concurrency": 2}),
        settler=Settler(groups),
    )

    assert (generator.peak, len(generator.finished_before_overview)) == (2, 6)


async def test_한_안건의_실패가_다른_안건의_해석을_막지_않습니다() -> None:
    def reading(inputs: AgendaReadingInputDto) -> AgendaProseDraftDto:
        if inputs.proposals[0].reference == ref(1):
            raise RuntimeError("첫 안건 실패")
        return AgendaProseDraftDto("해석 제목", "둘째 안건의 핵심입니다.", (1,))

    result = await summarize(decisions(6), Generator(reading=reading), settler=Settler(TWO_AGENDAS))

    assert (result.readings, [s.summary for s in result.result.sections]) == (
        (UnitFailure.FAILED, None),
        [None, "둘째 안건의 핵심입니다."],
    )


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (ValueError("깨진 출력"), UnitFailure.INVALID_OUTPUT),
        (MeetingInputTooLargeError("입력 초과"), UnitFailure.INPUT_TOO_LARGE),
        (RuntimeError("연결 실패"), UnitFailure.FAILED),
    ],
)
async def test_해석_실패는_빈_요약과_사유로_남습니다(
    error: Exception, failure: UnitFailure
) -> None:
    outcome = await summarize(decisions(3), Generator(reading=error))

    assert (outcome.readings, outcome.result.sections[0].summary) == ((failure,), None)


async def test_범위_밖_근거만_있는_해석은_실패로_남습니다() -> None:
    generator = Generator(reading=lambda _: AgendaProseDraftDto("제목", "핵심입니다.", (99,)))
    outcome = await summarize(decisions(3), generator)

    assert outcome.readings == (UnitFailure.REFERENCE_OUT_OF_RANGE,)


async def test_해석의_시간_초과도_다른_단계로_전파하지_않습니다() -> None:
    outcome = await summarize(
        decisions(3), Generator(pause=1), POLICY.model_copy(update={"unit_timeout_seconds": 0.01})
    )

    assert (outcome.readings, outcome.result.sections[0].summary) == ((UnitFailure.TIMEOUT,), None)


async def test_정리_실패는_안건_제목과_null_정리로_남습니다() -> None:
    outcome = await summarize(decisions(3), Generator(overview=RuntimeError("정리 실패")))

    assert (
        outcome.overview,
        outcome.result.headline,
        outcome.result.abstract,
        outcome.result.decisions,
    ) == (
        UnitFailure.FAILED,
        "안건 제목",
        None,
        (),
    )


async def test_확정_제목은_해석_실패에도_그대로_보존합니다() -> None:
    outcome = await summarize(
        decisions(3),
        Generator(reading=RuntimeError("실패")),
        settler=Settler((("[AGENDA] 캐시 도입 {broken", None),)),
    )

    assert outcome.result.sections[0].title == "[AGENDA] 캐시 도입 {broken"


async def test_첫_명제에서_고른_대체_제목도_출력_거르기를_거칩니다() -> None:
    inputs = decisions(3)
    first = replace(inputs.proposals[0], content="P1 캐시 도입 [OVERVIEW]")
    inputs = replace(inputs, proposals=(first, *inputs.proposals[1:]))
    outcome = await summarize(
        inputs, Generator(reading=RuntimeError("실패")), settler=Settler(None)
    )

    assert outcome.result.sections[0].title == "캐시 도입"


async def test_빈_회의는_요약_모델을_부르지_않습니다() -> None:
    generator = Generator()
    outcome = await summarize(meeting(), generator)

    assert (
        outcome.result.headline,
        outcome.result.abstract,
        generator.readings,
        generator.overviews,
    ) == (
        None,
        None,
        [],
        [],
    )


async def test_안건_없음_확정도_정상_빈_요약으로_남습니다() -> None:
    generator = Generator()
    outcome = await summarize(decisions(3), generator, settler=Settler(()))

    assert (outcome.result.sections, outcome.result.decisions, generator.overviews) == ((), (), [])


async def test_바깥_취소는_대체_결과로_삼키지_않습니다() -> None:
    generator = Generator(pause=10)
    built = summarizer(generator)
    task = asyncio.create_task(built.summarize_agendas(decisions(3), ref(9).id))
    try:
        with anyio.fail_after(2):
            while not generator.readings:
                await anyio.lowlevel.checkpoint()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

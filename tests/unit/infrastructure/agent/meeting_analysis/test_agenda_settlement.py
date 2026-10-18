"""요약 경로를 바꿔도 회의 뒤 확정과 마지막 확정의 호환을 유지합니다."""

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.agenda_fixtures import (
    TWO_AGENDAS,
    Generator,
    Prior,
    Settler,
    decisions,
    kept,
    live,
    meeting,
    ref,
    summarize,
    titles,
)

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.identifiers.tsid import Tsid


def _live() -> Prior:
    return live(kept(1, "회의 중 일정", 1, 2, 3), kept(2, "회의 중 예산", 4, 5, 6))


async def test_확정이_빈_답으로_끝나면_회의_중_마지막_안건을_씁니다() -> None:
    summary = await summarize(decisions(6), Generator(), settler=Settler(None), prior=_live())

    assert titles(summary) == ["회의 중 일정", "회의 중 예산"]


async def test_확정이_빈_답으로_끝나면_안건_나누기_실패로_셉니다() -> None:
    summary = await summarize(decisions(6), Generator(), settler=Settler(None), prior=_live())

    assert summary.segmentation is UnitFailure.INVALID_OUTPUT


async def test_확정이_빈_답이고_직전_안건도_없으면_개수로_자릅니다() -> None:
    summary = await summarize(decisions(6), Generator(), settler=Settler(None))

    assert [(s.agenda_id, s.ref, s.title) for s in summary.result.sections] == [
        (None, "split-1", "해석 제목")
    ]


async def test_확정이_실패해도_회의_중_마지막_안건의_id_를_잇습니다() -> None:
    summary = await summarize(
        decisions(6), Generator(), settler=Settler(RuntimeError("연결 실패")), prior=_live()
    )

    assert [s.agenda_id for s in summary.result.sections] == [Tsid(501), Tsid(502)]


async def test_시간을_넘긴_확정은_시간_초과로_남고_회의_중_마지막_안건을_씁니다() -> None:
    summary = await summarize(
        decisions(6), Generator(), settler=Settler(pause=1), prior=_live(), settle_seconds=0.01
    )

    assert (summary.segmentation, titles(summary)) == (
        UnitFailure.TIMEOUT,
        ["회의 중 일정", "회의 중 예산"],
    )


async def test_안건_행을_못_읽으면_요약을_실패시켜_재시도에_맡깁니다() -> None:
    """덮어쓸 행을 모른 채 sections 를 쓰면 사람이 적은 안건과 id 를 잃습니다."""
    with pytest.raises(RuntimeError):
        await summarize(decisions(6), Generator(), prior=Prior(RuntimeError("server 연결 실패")))


async def test_명제가_없는_회의는_사람이_적은_안건을_그대로_둡니다() -> None:
    summary = await summarize(meeting(), Generator(), prior=live(kept(1, "예산")))

    assert [s.title for s in summary.result.sections] == ["예산"]


async def test_확정은_회의_중_안건과_소속이_겹치면_그_id_를_잇습니다() -> None:
    summary = await summarize(
        decisions(6), Generator(), settler=Settler(TWO_AGENDAS), prior=_live()
    )

    assert [(s.agenda_id, s.title) for s in summary.result.sections] == [
        (Tsid(501), "일정"),
        (Tsid(502), "예산"),
    ]


async def test_확정이_정한_제목을_해석_제목이_덮지_않습니다() -> None:
    summary = await summarize(decisions(3), Generator())

    assert titles(summary) == ["안건 제목"]


@pytest.mark.parametrize("title", ["[긴급] 명제 묶음 검토", "Sprint Planning", "D1 출시"])
@pytest.mark.parametrize("fails", [False, True])
async def test_저장된_안건_제목은_모델_출력으로_다시_거르지_않습니다(
    title: str, fails: bool
) -> None:
    prior = Prior(NoteAgendasDto(40, (kept(1, title, 1, 2, 3),)))
    generator = Generator(reading=RuntimeError("해석 실패")) if fails else Generator()

    summary = await summarize(decisions(3), generator, prior=prior)

    assert [(s.agenda_id, s.title) for s in summary.result.sections] == [(Tsid(501), title)]


async def test_소속이_없어진_회의_중_안건은_요약에서_빠집니다() -> None:
    settler = Settler((("예산", ()), ("일정", None)))

    summary = await summarize(
        decisions(3), Generator(), settler=settler, prior=live(kept(1, "예산"))
    )

    assert [s.title for s in summary.result.sections] == ["일정"]


async def test_어느_안건에도_없는_명제는_어느_요약_안건에도_없습니다() -> None:
    summary = await summarize(decisions(3), Generator(), settler=Settler((("일정", (1, 2)),)))

    assert [s.members for s in summary.result.sections] == [(ref(1), ref(2))]


async def test_요약은_마지막_발화를_확정_기준_sequence_로_싣습니다() -> None:
    summary = await summarize(decisions(3), Generator())

    assert summary.result.as_of_sequence == 40


async def test_회의_중_확정으로_물러서면_그_확정의_sequence_를_싣습니다() -> None:
    """회의 끝을 싣으면 화면이 그 뒤 명제를 「확정이 보고도 어디에도 넣지 않은 명제」로 읽습니다."""
    summary = await summarize(decisions(6), Generator(), settler=Settler(None), prior=_live())

    assert summary.result.as_of_sequence == 20


async def test_회의_중_확정이_안건_없음이었으면_실패해도_자르지_않는다() -> None:
    """「안건 없음」도 확정한 결과입니다. 확정한 적이 없을 때만 개수로 자릅니다."""
    nothing = Prior(NoteAgendasDto(20, ()))

    summary = await summarize(decisions(6), Generator(), settler=Settler(None), prior=nothing)

    assert (summary.result.sections, summary.result.as_of_sequence) == ((), 20)


async def test_회의_중_확정이_회의_끝까지_반영했으면_다시_부르지_않는다() -> None:
    """회의 뒤에는 남은 명제만 붙이므로, 남은 것이 없으면 호출이 없습니다."""
    settler = Settler()
    done = Prior(
        NoteAgendasDto(40, (kept(1, "회의 중 일정", 1, 2, 3), kept(2, "회의 중 예산", 4, 5, 6)))
    )

    await summarize(decisions(6), Generator(), settler=settler, prior=done)

    assert settler.requests == []

"""안건 요약 그래프입니다. 회의 뒤 안건 확정 → 안건 해석(단위마다 병렬)·결정 종합 → `SummaryResult` 조립.

단위 하나가 실패하거나 시간을 넘겨도 결과는 나오고, 바깥 취소는 대체 결과로 삼키지 않습니다.
"""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

import anyio
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.context import register_configure_hook

from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleRequestDto,
)
from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingDraftDto,
    AgendaReadingInputDto,
    AgendaSummaryDto,
    ConclusionChangeDraftDto,
    DecisionSynthesisDraftDto,
    DecisionSynthesisInputDto,
    DroppedItemsDto,
    NumberedSentenceDraftDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
    TopicLineDraftDto,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
    SourceReadDto,
)
from heymoa.application.dto.meeting_analysis.summary import AgendaSectionDto, SummarySentenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import (
    AgendaSummaryPolicy,
    MeetingInputTooLargeError,
)
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.analysis.agenda_graph import (
    LangGraphAgendaSummarizer,
)
from heymoa.infrastructure.policies.loading import load_policies

POLICY = AgendaSummaryPolicy(
    min_agenda_proposals=3,
    max_unit_proposals=12,
    unit_timeout_seconds=1,
    max_concurrency=4,
    synthesize_with_reading=True,
    max_lead_decisions=2,
    screen_lead_candidates=True,
    reconcile_split_conclusions=True,
)

D, T, Q = ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.QUESTION


def ref(number: int) -> ProposalReferenceDto:
    return ProposalReferenceDto(Tsid(number), 1)


def proposal(
    number: int,
    kind: ProposalKind = D,
    *,
    sequence: int | None = None,
    resolves: ProposalReferenceDto | None = None,
) -> MeetingProposalDto:
    """명제 `number` 는 발화 `sequence`(기본은 같은 번호)를 인용합니다."""
    cited = number if sequence is None else sequence
    return MeetingProposalDto(
        ref(number),
        kind,
        f"명제 {number} 의 본문입니다",
        ProposalStatus.OPEN,
        None,
        (OriginalCitationDto(Tsid(1000 + cited), CitationRole.SUPPORTS),),
        resolves,
    )


def meeting(
    *proposals: MeetingProposalDto, speakers: dict[int, str] | None = None
) -> MeetingInputDto:
    """발화 1~40 입니다. `speakers` 에 없는 발화는 화자 a 입니다."""
    said = speakers or {}
    return MeetingInputDto(
        Tsid(200),
        Tsid(201),
        SourceReadDto(None, True, True, ()),
        proposals,
        tuple(
            MeetingUtteranceDto(Tsid(1000 + s), s, f"발화 {s}", said.get(s, "a"), s * 1000)
            for s in range(1, 41)
        ),
        (MeetingSpeakerDto("a", "가"), MeetingSpeakerDto("b", "나")),
        date(2026, 9, 11),
        0,
        (),
        (),
    )


def decisions(count: int) -> MeetingInputDto:
    return meeting(*(proposal(n) for n in range(1, count + 1)))


def says(text: str, *numbers: int) -> NumberedSentenceDraftDto:
    return NumberedSentenceDraftDto(text, numbers)


def concluding(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
    """단위 첫 명제를 결론으로, 나머지를 설명으로 씁니다."""
    rest = tuple(range(2, len(inputs.proposals) + 1))
    return AgendaReadingDraftDto(
        "해석 제목",
        (says("설명입니다.", *rest),) if rest else (),
        (says("첫 결정을 정했습니다.", 1),),
        (),
    )


@dataclass
class Agendas:
    """`AgendaSummaryGenerator` 의 가짜입니다. 값 대신 예외를 주면 그 호출이 실패합니다.

    `slow` 에 든 처리 단위 순번(0 기반)의 해석은 `pause` 만큼 더 기다립니다.
    """

    reading: Callable[[AgendaReadingInputDto], AgendaReadingDraftDto] | Exception = concluding
    synthesis: DecisionSynthesisDraftDto | Exception = DecisionSynthesisDraftDto(
        "회의 제목", (says("첫 결정입니다.", 1),)
    )
    reconciliation: (
        ReconciliationDraftDto
        | Exception
        | Callable[[ReconciliationInputDto], ReconciliationDraftDto]
    ) = ReconciliationDraftDto(())
    pause: float = 0
    reconcile_pause: float = 0
    """대조 호출만 이만큼 더 기다립니다."""
    slow: frozenset[int] = frozenset()
    readings: list[AgendaReadingInputDto] = field(default_factory=list)
    syntheses: list[DecisionSynthesisInputDto] = field(default_factory=list)
    reconciliations: list[ReconciliationInputDto] = field(default_factory=list)
    active: int = 0
    peak: int = 0
    """해석·종합 호출이 동시에 돈 최대 수입니다."""
    reconciling: int = 0
    reconcile_peak: int = 0
    """대조 호출이 동시에 돈 최대 수입니다."""
    readings_before_synthesis: int | None = None
    """종합이 시작할 때 이미 시작한 해석 수입니다."""

    async def _call(self) -> None:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await anyio.sleep(self.pause)
        self.active -= 1

    async def read_agenda(
        self, inputs: AgendaReadingInputDto, run_id: Tsid
    ) -> AgendaReadingDraftDto:
        order = len(self.readings)
        self.readings.append(inputs)
        await self._call()
        if order in self.slow:
            await anyio.sleep(self.pause)
        if isinstance(self.reading, Exception):
            raise self.reading
        return self.reading(inputs)

    async def synthesize_decisions(
        self, inputs: DecisionSynthesisInputDto, run_id: Tsid
    ) -> DecisionSynthesisDraftDto:
        self.syntheses.append(inputs)
        self.readings_before_synthesis = len(self.readings)
        await self._call()
        if isinstance(self.synthesis, Exception):
            raise self.synthesis
        return self.synthesis

    async def reconcile_conclusions(
        self, inputs: ReconciliationInputDto, run_id: Tsid
    ) -> ReconciliationDraftDto:
        self.reconciliations.append(inputs)
        self.reconciling += 1
        self.reconcile_peak = max(self.reconcile_peak, self.reconciling)
        await self._call()
        await anyio.sleep(self.reconcile_pause)
        self.reconciling -= 1
        if isinstance(self.reconciliation, Exception):
            raise self.reconciliation
        if callable(self.reconciliation):
            return self.reconciliation(inputs)
        return self.reconciliation


type Settled = tuple[tuple[str, tuple[int, ...] | None], ...]
"""확정 답의 안건마다 (제목, 소속 명제 번호)입니다. 번호가 None 이면 보낸 명제 전부입니다."""

ALL: Settled = (("안건 제목", None),)


@dataclass
class Settler:
    """`AgendaSettler` 의 가짜입니다. None 이면 빈 답으로 끝난 확정, 예외면 확정 실패입니다.

    답의 안건 번호는 1 부터 `agendas` 순서입니다. 출발점에 사람이 적은 안건이 있으면 같은 번호가 그 안건을
    잇습니다.
    """

    agendas: Settled | None | Exception = ALL
    pause: float = 0
    requests: list[SettleRequestDto] = field(default_factory=list)

    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        self.requests.append(request)
        await anyio.sleep(self.pause)
        if isinstance(self.agendas, Exception):
            raise self.agendas
        if self.agendas is None:
            return None
        numbered = list(enumerate(self.agendas, 1))

        def number(proposal: Tsid) -> int | None:
            return next(
                (
                    n
                    for n, (_, members) in numbered
                    if members is None or proposal in {Tsid(m) for m in members}
                ),
                None,
            )

        return SettleAnswerDto(
            tuple(SettledAgendaDto(n, title, False) for n, (title, _) in numbered),
            tuple((p.id, number(p.id)) for p in request.proposals),
        )


@dataclass
class Prior:
    """`NoteAgendas` 의 가짜입니다. 회의 중 마지막 확정을 돌려주고, 예외면 읽기에 실패합니다."""

    agendas: NoteAgendasDto | Exception = field(default_factory=lambda: NoteAgendasDto(None, ()))
    loads: int = 0

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        self.loads += 1
        if isinstance(self.agendas, Exception):
            raise self.agendas
        return self.agendas

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        raise AssertionError("회의 뒤 요약은 안건 행을 직접 쓰지 않습니다")


def summarizer(
    generator: Agendas,
    policy: AgendaSummaryPolicy = POLICY,
    settler: Settler | None = None,
    prior: Prior | None = None,
    *,
    settle_seconds: float = 1,
) -> LangGraphAgendaSummarizer:
    # 실시간 끝 마무리 기다림은 test_handoff_wait 가 봅니다. 여기서는 실제 시간을 기다리지 않습니다
    agendas = load_policies().agendas.model_copy(update={"handoff_wait_seconds": 0})
    settlement = MeetingAgendaSettlement(prior or Prior(), settler or Settler(), agendas)
    return LangGraphAgendaSummarizer(generator, policy, settlement, settle_seconds)


async def summarize(
    inputs: MeetingInputDto,
    generator: Agendas,
    policy: AgendaSummaryPolicy = POLICY,
    settler: Settler | None = None,
    prior: Prior | None = None,
    *,
    settle_seconds: float = 1,
) -> AgendaSummaryDto:
    built = summarizer(generator, policy, settler, prior, settle_seconds=settle_seconds)
    return await built.summarize_agendas(inputs, Tsid(9))


TWO_AGENDAS: Settled = (("일정", (1, 2, 3)), ("예산", (4, 5, 6)))
NO_LEAD = DecisionSynthesisDraftDto("회의 제목", ())
"""결정이 없는 종합입니다. 안건 결론이 회의 결정과 겹쳐 빠지지 않습니다."""


def section_sentences(section: AgendaSectionDto) -> tuple[SummarySentenceDto, ...]:
    return (*section.description, *section.conclusions, *section.open_items)


async def test_안건마다_요약_안건_하나이고_제목은_안건_제목입니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(TWO_AGENDAS))

    assert [p.title for p in summary.result.sections] == ["일정", "예산"]


async def test_처리_단위로_나눈_안건의_해석은_요약_안건_하나로_합칩니다() -> None:
    summary = await summarize(decisions(14), Agendas(synthesis=NO_LEAD))

    (section,) = summary.result.sections
    assert [s.text for s in section_sentences(section)].count("첫 결정을 정했습니다.") == 2


async def test_회의_결정이_말한_명제만_가리키는_안건_결론은_뺍니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(TWO_AGENDAS))

    first, second = summary.result.sections
    assert (
        [s.text for s in section_sentences(first)],
        [s.text for s in section_sentences(second)],
    ) == (
        ["설명입니다."],
        ["설명입니다.", "첫 결정을 정했습니다."],
    )


async def test_회의_결정_둘의_명제를_묶은_안건_결론은_남깁니다() -> None:
    generator = Agendas(
        reading=lambda inputs: AgendaReadingDraftDto(
            "t", (says("설명입니다.", 1),), (says("둘을 묶어 정했습니다.", 1, 2),), ()
        ),
        synthesis=DecisionSynthesisDraftDto(
            "회의 제목", (says("첫 결정입니다.", 1), says("둘째 결정입니다.", 2))
        ),
    )

    summary = await summarize(decisions(2), generator)

    assert "둘을 묶어 정했습니다." in [
        s.text for s in section_sentences(summary.result.sections[0])
    ]


async def test_결론을_빼면_비는_안건은_결론을_그대로_둡니다() -> None:
    generator = Agendas(
        reading=lambda inputs: AgendaReadingDraftDto("t", (), (says("결정입니다.", 1),), ()),
    )

    summary = await summarize(decisions(1), generator)

    assert [s.text for s in section_sentences(summary.result.sections[0])] == ["결정입니다."]


async def test_종합의_결정은_근거_명제를_그대로_싣습니다() -> None:
    generator = Agendas(
        synthesis=DecisionSynthesisDraftDto("회의 제목", (says("예산을 정했습니다.", 5),)),
    )

    summary = await summarize(decisions(6), generator, settler=Settler(TWO_AGENDAS))

    assert [s.proposals for s in summary.result.decisions] == [(ref(5),)]


async def test_회의_결정_수는_정책_상한을_넘지_않습니다() -> None:
    many = tuple(says(f"결정 {n}", n) for n in range(1, 6))
    generator = Agendas(synthesis=DecisionSynthesisDraftDto("회의 제목", many))

    summary = await summarize(decisions(6), generator)

    assert len(summary.result.decisions) == POLICY.max_lead_decisions


async def test_확정이_실패하고_직전_안건도_없으면_개수로_자르고_제목은_첫_단위의_해석_제목입니다() -> (
    None
):
    summary = await summarize(decisions(6), Agendas(), settler=Settler(RuntimeError("연결 실패")))

    assert (summary.segmentation, [p.title for p in summary.result.sections]) == (
        UnitFailure.FAILED,
        ["해석 제목"],
    )


async def test_확정과_해석이_모두_실패하면_제목은_안건_첫_명제_본문_앞부분입니다() -> None:
    generator = Agendas(reading=RuntimeError())

    summary = await summarize(decisions(6), generator, settler=Settler(RuntimeError()))

    assert summary.result.sections[0].title.startswith("명제 1 의")


async def test_해석이_실패한_단위는_명제를_발화_순으로_늘어놓습니다() -> None:
    summary = await summarize(decisions(3), Agendas(reading=RuntimeError()))

    (section,) = summary.result.sections
    assert [s.proposals for s in section_sentences(section)] == [(ref(1),), (ref(2),), (ref(3),)]


async def test_해석_실패는_단위마다_사유로_남습니다() -> None:
    summary = await summarize(decisions(3), Agendas(reading=RuntimeError()))

    assert summary.readings == (UnitFailure.FAILED,)


async def test_종합이_실패하면_한_줄_요약은_결론이_가장_많은_안건의_제목입니다() -> None:
    inputs = meeting(proposal(1, Q), proposal(2, Q), proposal(3, Q), *map(proposal, range(4, 7)))
    generator = Agendas(synthesis=RuntimeError())

    summary = await summarize(inputs, generator, settler=Settler(TWO_AGENDAS))

    assert (summary.synthesis, summary.result.headline) == (UnitFailure.FAILED, "예산")


async def test_종합에_결정이_없어도_한_줄_요약은_종합의_것입니다() -> None:
    inputs = meeting(proposal(1, Q), proposal(2, Q), proposal(3, Q), *map(proposal, range(4, 7)))
    generator = Agendas(synthesis=DecisionSynthesisDraftDto("회의 제목", ()))

    summary = await summarize(inputs, generator, settler=Settler(TWO_AGENDAS))

    assert summary.result.headline == "회의 제목"


async def test_종합이_실패하면_회의_결정은_안건마다_해석의_첫_결론입니다() -> None:
    generator = Agendas(synthesis=RuntimeError())

    summary = await summarize(decisions(6), generator, settler=Settler(TWO_AGENDAS))

    assert [s.text for s in summary.result.decisions] == ["첫 결정을 정했습니다."] * 2


async def test_입력에_없는_번호는_참조_범위_위반입니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto("제목", (says("없는 번호", 99),), (), ())
    )

    summary = await summarize(decisions(3), generator)

    assert summary.readings == (UnitFailure.REFERENCE_OUT_OF_RANGE,)


async def test_범위_밖_번호만_버리고_남은_근거로_문장을_씁니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto("제목", (says("일부만 맞습니다.", 1, 99),), (), ())
    )

    summary = await summarize(decisions(3), generator)

    assert [s.proposals for s in section_sentences(summary.result.sections[0])] == [(ref(1),)]


async def test_근거가_다_틀린_문장만_버리고_해석은_성공합니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto(
            "제목", (says("없는 번호", 99), says("근거 없음"), says("맞습니다.", 2)), (), ()
        )
    )

    summary = await summarize(decisions(3), generator)

    assert (summary.readings, [s.text for s in section_sentences(summary.result.sections[0])]) == (
        (None,),
        ["맞습니다."],
    )


async def test_해석에서_버린_번호와_문장을_셉니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto(
            "제목", (says("없는 번호", 99), says("근거 없음"), says("맞습니다.", 2, 98)), (), ()
        )
    )

    summary = await summarize(decisions(3), generator)

    assert summary.dropped == DroppedItemsDto(reading=4)


async def test_근거가_모두_빈_해석은_구조화_출력_거절입니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto("제목", (says("근거 없음"),), (), ())
    )

    summary = await summarize(decisions(3), generator)

    assert summary.readings == (UnitFailure.INVALID_OUTPUT,)


async def test_종합은_틀린_결정만_버립니다() -> None:
    synthesis = DecisionSynthesisDraftDto(
        "회의 제목", (says("없는 번호", 99), says("맞습니다.", 1))
    )

    summary = await summarize(decisions(3), Agendas(synthesis=synthesis))

    assert (summary.synthesis, [s.text for s in summary.result.decisions]) == (None, ["맞습니다."])


async def test_종합의_결정이_모두_틀리면_참조_범위_위반입니다() -> None:
    synthesis = DecisionSynthesisDraftDto("회의 제목", (says("없는 번호", 99),))

    summary = await summarize(decisions(3), Agendas(synthesis=synthesis))

    assert summary.synthesis is UnitFailure.REFERENCE_OUT_OF_RANGE


async def test_문장이_없는_해석은_구조화_출력_거절입니다() -> None:
    generator = Agendas(reading=lambda _: AgendaReadingDraftDto("제목", (), (), ()))

    summary = await summarize(decisions(3), generator)

    assert summary.readings == (UnitFailure.INVALID_OUTPUT,)


async def test_시간을_넘긴_해석은_시간_초과입니다() -> None:
    policy = POLICY.model_copy(update={"unit_timeout_seconds": 0.01})

    summary = await summarize(decisions(3), Agendas(pause=1), policy)

    assert summary.readings == (UnitFailure.TIMEOUT,)


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (ValueError("스키마 위반"), UnitFailure.INVALID_OUTPUT),
        (MeetingInputTooLargeError(), UnitFailure.INPUT_TOO_LARGE),
        (TimeoutError(), UnitFailure.TIMEOUT),
        (RuntimeError("연결 실패"), UnitFailure.FAILED),
    ],
)
async def test_해석_실패의_사유는_예외_종류를_따릅니다(
    error: Exception, failure: UnitFailure
) -> None:
    summary = await summarize(decisions(3), Agendas(reading=error))

    assert summary.readings == (failure,)


async def test_입력에_없는_번호만_가리킨_해석은_참조_범위_위반으로_셉니다() -> None:
    def outside(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
        return AgendaReadingDraftDto("해석 제목", (), (says("없는 결정입니다.", 99),), ())

    summary = await summarize(decisions(3), Agendas(reading=outside))

    assert summary.readings == (UnitFailure.REFERENCE_OUT_OF_RANGE,)


async def test_자리를_기다린_시간은_단위_시간에_들지_않습니다() -> None:
    policy = POLICY.model_copy(update={"unit_timeout_seconds": 0.08, "max_concurrency": 1})

    summary = await summarize(decisions(14), Agendas(pause=0.05), policy)

    assert summary.readings == (None, None)


async def test_한_단위의_실패가_다른_단위를_막지_않습니다() -> None:
    def reading(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
        if inputs.proposals[0].reference == ref(1):
            raise RuntimeError("연결 실패")
        return concluding(inputs)

    summary = await summarize(decisions(14), Agendas(reading=reading))

    assert summary.readings == (UnitFailure.FAILED, None)


async def test_해석_결과는_끝난_순서가_아니라_처리_단위_순서입니다() -> None:
    generator = Agendas(pause=0.03, slow=frozenset({0}), synthesis=NO_LEAD)

    summary = await summarize(decisions(14), generator)

    (section,) = summary.result.sections
    conclusions = [
        s.proposals for s in section_sentences(section) if s.text == "첫 결정을 정했습니다."
    ]
    assert conclusions == [(ref(1),), (ref(8),)]


async def test_바깥_취소는_대체_결과로_삼키지_않습니다() -> None:
    policy = POLICY.model_copy(update={"unit_timeout_seconds": 10})
    task = asyncio.create_task(summarize(decisions(3), Agendas(pause=1), policy))
    await asyncio.sleep(0.05)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("발화자가 일정을 정리합니다.", "일정을 정리합니다."),
        ("상대방은 예산을 확인합니다.", "예산을 확인합니다."),
        ("이 묶음에서는 일정을 정했습니다.", "이 안건에서는 일정을 정했습니다."),
        ("결정 명제를 따릅니다.", "결정 논의를 따릅니다."),
        ("대화자 목록을 정리합니다.", "대화자 목록을 정리합니다."),
    ],
)
async def test_사용자_문장에_대체_주어와_내부_용어를_남기지_않습니다(text: str, shown: str) -> None:
    generator = Agendas(reading=lambda _: AgendaReadingDraftDto("제목", (says(text, 1),), (), ()))

    summary = await summarize(decisions(3), generator)

    assert section_sentences(summary.result.sections[0])[0].text == shown


async def test_결론으로_쓴_명제는_미결로_남기지_않습니다() -> None:
    generator = Agendas(
        reading=lambda _: AgendaReadingDraftDto(
            "제목", (), (says("질문에 답했습니다.", 1, 2),), (says("질문이 남았습니다.", 1),)
        )
    )

    summary = await summarize(meeting(proposal(1, Q), proposal(2), proposal(3)), generator)

    assert "질문이 남았습니다." not in [
        s.text for s in section_sentences(summary.result.sections[0])
    ]


async def test_회의_안에서_답한_질문은_미결로_남기지_않습니다() -> None:
    def reading(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
        return AgendaReadingDraftDto("제목", (says("설명", 2),), (), (says("답이 없습니다.", 1),))

    inputs = meeting(proposal(1, Q), proposal(2), proposal(3), proposal(4, resolves=ref(1)))
    summary = await summarize(inputs, Agendas(reading=reading))

    texts = [s.text for p in summary.result.sections for s in section_sentences(p)]
    assert "답이 없습니다." not in texts


async def test_한_사람이_이어서_말한_결정은_도입_후보에서_뺍니다() -> None:
    generator = Agendas()
    inputs = meeting(proposal(1), proposal(2, sequence=20), proposal(3), speakers={21: "b"})

    await summarize(inputs, generator)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(2)]


async def test_한_사람이_이어서_말한_할_일도_도입_후보에_남깁니다() -> None:
    """짧은 팀 회의의 할 일은 받는 말 없이 한 사람이 정리하는 일이 많습니다."""
    generator = Agendas()
    inputs = meeting(proposal(1), proposal(2, sequence=20), proposal(3, T), speakers={21: "b"})

    await summarize(inputs, generator)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(3), ref(2)]


async def test_받는_말이_없는_할_일이_뒤따라도_결정은_도입_후보에서_뺍니다() -> None:
    """할 일은 거르지 않아도 결정을 살리는 신호는 아닙니다. 살리면 원고 속 결정이 모두 돌아옵니다."""
    generator = Agendas()
    inputs = meeting(proposal(1), proposal(2, T), speakers={21: "b"})

    await summarize(inputs, generator)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(2)]


async def test_뒤따르는_할_일이_있는_결정은_도입_후보입니다() -> None:
    generator = Agendas()
    inputs = meeting(proposal(1), proposal(2), proposal(3, T, sequence=20), speakers={21: "b"})

    await summarize(inputs, generator)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(1), ref(2), ref(3)]


async def test_거르기를_끄면_결정과_할_일이_모두_도입_후보입니다() -> None:
    generator = Agendas()
    inputs = meeting(proposal(1), proposal(2, sequence=20), proposal(3), speakers={21: "b"})
    policy = POLICY.model_copy(update={"screen_lead_candidates": False})

    await summarize(inputs, generator, policy)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(1), ref(3), ref(2)]


async def test_화자가_한_명뿐이면_도입_후보를_거르지_않습니다() -> None:
    generator = Agendas()

    await summarize(decisions(3), generator)

    (synthesis,) = generator.syntheses
    assert len(synthesis.proposals) == 3


async def test_결론이_두_처리_단위에서_나온_안건을_셉니다() -> None:
    summary = await summarize(decisions(14), Agendas())

    assert summary.split_conclusions == 1


async def test_종합이_해석과_동시에_돌면_해석_결론을_싣지_않습니다() -> None:
    generator = Agendas()

    await summarize(decisions(3), generator)

    assert generator.syntheses[0].conclusions == ()


async def test_종합이_해석_뒤에_돌면_해석_결론을_싣습니다() -> None:
    generator = Agendas()
    policy = POLICY.model_copy(update={"synthesize_with_reading": False})

    await summarize(decisions(3), generator, policy)

    assert [s.text for s in generator.syntheses[0].conclusions] == ["첫 결정을 정했습니다."]


async def test_종합의_주제_한_줄이_그_안건의_한_줄_요약이_됩니다() -> None:
    line = TopicLineDraftDto(2, "예산 상한을 정한다")
    generator = Agendas(synthesis=DecisionSynthesisDraftDto("회의 제목", (), (line,)))
    policy = POLICY.model_copy(update={"synthesize_with_reading": False})

    summary = await summarize(decisions(6), generator, policy, settler=Settler(TWO_AGENDAS))

    assert [p.summary for p in summary.result.sections] == [None, "예산 상한을 정한다"]


async def test_종합이_해석_뒤에_돌면_모든_처리_단위의_해석을_기다려_한_번_돕니다() -> None:
    generator = Agendas()
    policy = POLICY.model_copy(update={"synthesize_with_reading": False})

    await summarize(decisions(14), generator, policy)

    assert [len(s.conclusions) for s in generator.syntheses] == [2]


@pytest.mark.parametrize("max_concurrency", [1, 2])
async def test_종합을_해석과_동시에_돌려도_동시_호출은_상한을_넘지_않습니다(
    max_concurrency: int,
) -> None:
    generator = Agendas(pause=0.01)
    policy = POLICY.model_copy(update={"max_concurrency": max_concurrency})

    await summarize(decisions(30), generator, policy)

    assert generator.peak == max_concurrency


async def test_종합은_해석보다_먼저_동시_실행_자리를_받습니다() -> None:
    """처리 단위가 상한보다 많아도 종합이 해석 뒤에 줄 서지 않습니다."""
    generator = Agendas(pause=0.01)
    policy = POLICY.model_copy(update={"max_concurrency": 2})

    await summarize(decisions(30), generator, policy)

    assert generator.readings_before_synthesis is not None
    assert generator.readings_before_synthesis < policy.max_concurrency


async def test_명제가_없으면_모델을_부르지_않고_빈_요약입니다() -> None:
    generator = Agendas()

    summary = await summarize(meeting(), generator)

    assert (summary.result.headline, generator.readings) == (None, [])


class Runs(BaseCallbackHandler):
    """시작한 실행의 이름을 순서대로 적습니다."""

    def __init__(self) -> None:
        self.started: list[str] = []

    def on_chain_start(self, serialized: Any, inputs: Any, **kwargs: Any) -> None:
        self.started.append(str(kwargs.get("name")))


_RUNS: ContextVar[Runs | None] = ContextVar("agenda_graph_runs", default=None)
register_configure_hook(_RUNS, inheritable=True)
"""그래프 안 노드 실행까지 보려고 상속되는 훅으로 겁니다. 값이 없으면 아무 데도 안 붙습니다."""


def by_piece(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
    """조각마다 다른 결론을 냅니다. 첫 조각은 일반 배터리, 둘째 조각은 손 발전기입니다."""
    first = inputs.proposals[0].reference == ref(1)
    text = "일반 배터리를 쓰기로 했습니다." if first else "손 발전기를 쓰기로 했습니다."
    return AgendaReadingDraftDto("t", (says("설명입니다.", 2),), (says(text, 1),), ())


CHANGED = ConclusionChangeDraftDto(
    1, 2, "처음에는 일반 배터리를 검토했으나 손 발전기로 바꿨습니다."
)


def sentences(summary: AgendaSummaryDto) -> list[str]:
    return [s.text for p in summary.result.sections for s in section_sentences(p)]


async def test_나뉜_안건에서_뒤_조각과_다른_앞_조각의_결론은_바뀐_결정으로_옮깁니다() -> None:
    generator = Agendas(
        reading=by_piece, synthesis=NO_LEAD, reconciliation=ReconciliationDraftDto((CHANGED,))
    )

    summary = await summarize(decisions(14), generator)

    assert sentences(summary) == [
        "설명입니다.",
        "처음에는 일반 배터리를 검토했으나 손 발전기로 바꿨습니다.",
        "설명입니다.",
        "손 발전기를 쓰기로 했습니다.",
    ]


async def test_대조는_바꾼_결론_수와_대조한_안건을_남깁니다() -> None:
    generator = Agendas(
        reading=by_piece, synthesis=NO_LEAD, reconciliation=ReconciliationDraftDto((CHANGED,))
    )

    summary = await summarize(decisions(14), generator)

    assert (summary.reconciliations, summary.changed_conclusions) == ((None,), 1)


async def test_대조_입력은_조각_순서의_결론입니다() -> None:
    generator = Agendas(reading=by_piece, synthesis=NO_LEAD)

    await summarize(decisions(14), generator)

    (inputs,) = generator.reconciliations
    assert [(piece, s.text) for piece, s in inputs.conclusions] == [
        (0, "일반 배터리를 쓰기로 했습니다."),
        (1, "손 발전기를 쓰기로 했습니다."),
    ]


async def test_대조가_실패하면_조각_결론을_그대로_합칩니다() -> None:
    generator = Agendas(
        reading=by_piece, synthesis=NO_LEAD, reconciliation=RuntimeError("연결 실패")
    )

    summary = await summarize(decisions(14), generator)

    assert (summary.reconciliations, sentences(summary)) == (
        (UnitFailure.FAILED,),
        [
            "설명입니다.",
            "설명입니다.",
            "일반 배터리를 쓰기로 했습니다.",
            "손 발전기를 쓰기로 했습니다.",
        ],
    )


async def test_앞_결론이_뒤_결론보다_뒤를_가리키는_대조_항목은_그_항목만_버립니다() -> None:
    backwards = ConclusionChangeDraftDto(2, 1, "거꾸로 된 항목입니다.")
    generator = Agendas(
        reading=by_piece,
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto((backwards, CHANGED)),
    )

    summary = await summarize(decisions(14), generator)

    assert (summary.changed_conclusions, summary.dropped.reconciliation) == (1, 1)


async def test_나뉘지_않은_안건은_대조를_부르지_않습니다() -> None:
    generator = Agendas()

    summary = await summarize(decisions(6), generator, settler=Settler(TWO_AGENDAS))

    assert (generator.reconciliations, summary.reconciliations) == ([], ())


async def test_대조를_끄면_나뉜_안건도_대조를_부르지_않습니다() -> None:
    generator = Agendas(reading=by_piece, synthesis=NO_LEAD)
    policy = POLICY.model_copy(update={"reconcile_split_conclusions": False})

    await summarize(decisions(14), generator, policy)

    assert generator.reconciliations == []


async def test_해석_뒤_종합은_대조를_기다리지_않고_조각_결론을_다룬_순서로_받습니다() -> None:
    """엇갈린 결론 가운데 무엇을 최종으로 쓸지는 종합 지시문의 「뒤쪽을 쓴다」 규칙이 정합니다."""
    generator = Agendas(reading=by_piece, reconciliation=ReconciliationDraftDto((CHANGED,)))
    policy = POLICY.model_copy(update={"synthesize_with_reading": False})

    await summarize(decisions(14), generator, policy)

    assert [[s.text for s in g.conclusions] for g in generator.syntheses] == [
        ["일반 배터리를 쓰기로 했습니다.", "손 발전기를 쓰기로 했습니다."]
    ]


async def test_해석과_종합을_동시에_돌려도_조립은_대조_뒤에_한_번입니다() -> None:
    generator = Agendas(
        reading=by_piece, synthesis=NO_LEAD, reconciliation=ReconciliationDraftDto((CHANGED,))
    )
    built = summarizer(generator)

    runs = Runs()
    token = _RUNS.set(runs)
    try:
        await built.summarize_agendas(decisions(14), Tsid(9))
    finally:
        _RUNS.reset(token)

    assert [name for name in runs.started if name in {"reconcile", "assemble"}] == [
        "reconcile",
        "assemble",
    ]


def by_unit(*conclusions: str | None) -> Callable[[AgendaReadingInputDto], AgendaReadingDraftDto]:
    """처리 단위 순번마다 결론 하나를 냅니다. None 이면 그 단위는 결론 없이 설명만 씁니다.

    명제 30 개는 10 개씩 세 단위로 나뉘므로 단위 순번은 첫 명제 번호로 가립니다.
    """

    def reading(inputs: AgendaReadingInputDto) -> AgendaReadingDraftDto:
        first = inputs.proposals[0].reference
        text = next(c for i, c in enumerate(conclusions) if first == ref(10 * i + 1))
        return AgendaReadingDraftDto(
            "t", (says("설명입니다.", 2),), (says(text, 1),) if text else (), ()
        )

    return reading


PICK_A, PICK_B, PICK_C, PICK_D = (f"{name} 를 쓰기로 했습니다." for name in "ABCD")
FRONT_AND_BACK: Settled = (("앞", tuple(range(1, 21))), ("뒤", tuple(range(21, 41))))


async def test_세_조각에서_연쇄로_바뀐_결론은_마지막_결론만_남고_경위가_조각마다_남습니다() -> None:
    generator = Agendas(
        reading=by_unit(PICK_A, PICK_B, PICK_C),
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto(
            (
                ConclusionChangeDraftDto(1, 2, "A 에서 B 로 바꿨습니다."),
                ConclusionChangeDraftDto(2, 3, "B 에서 C 로 바꿨습니다."),
            )
        ),
    )

    summary = await summarize(decisions(30), generator)

    assert sentences(summary) == [
        "설명입니다.",
        "A 에서 B 로 바꿨습니다.",
        "설명입니다.",
        "B 에서 C 로 바꿨습니다.",
        "설명입니다.",
        PICK_C,
    ]


async def test_같은_앞_결론을_가리킨_더_앞선_짝은_버린_항목으로_셉니다() -> None:
    generator = Agendas(
        reading=by_unit(PICK_A, PICK_B, PICK_C),
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto(
            (
                ConclusionChangeDraftDto(1, 2, "A 에서 B 로 바꿨습니다."),
                ConclusionChangeDraftDto(1, 3, "A 에서 C 로 바꿨습니다."),
            )
        ),
    )

    summary = await summarize(decisions(30), generator)

    assert (summary.changed_conclusions, summary.dropped.reconciliation) == (1, 1)


async def test_같은_앞_결론을_여러_뒤_결론이_가리키면_가장_뒤_결론의_경위를_남깁니다() -> None:
    generator = Agendas(
        reading=by_unit(PICK_A, PICK_B, PICK_C),
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto(
            (
                ConclusionChangeDraftDto(1, 2, "A 에서 B 로 바꿨습니다."),
                ConclusionChangeDraftDto(1, 3, "A 에서 C 로 바꿨습니다."),
            )
        ),
    )

    summary = await summarize(decisions(30), generator)

    assert sentences(summary)[:2] == ["설명입니다.", "A 에서 C 로 바꿨습니다."]


async def test_대조가_짝을_내지_않으면_조각_결론을_모두_남기고_성공으로_셉니다() -> None:
    generator = Agendas(reading=by_piece, synthesis=NO_LEAD)

    summary = await summarize(decisions(14), generator)

    assert (summary.reconciliations, summary.changed_conclusions, sentences(summary)) == (
        (None,),
        0,
        [
            "설명입니다.",
            "설명입니다.",
            "일반 배터리를 쓰기로 했습니다.",
            "손 발전기를 쓰기로 했습니다.",
        ],
    )


async def test_결론_없는_조각은_대조_번호를_차지하지_않습니다() -> None:
    generator = Agendas(
        reading=by_unit(PICK_A, None, PICK_C, PICK_D),
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto(
            (ConclusionChangeDraftDto(2, 3, "C 에서 D 로 바꿨습니다."),)
        ),
    )

    summary = await summarize(decisions(40), generator)

    assert sentences(summary) == [
        "설명입니다.",
        "설명입니다.",
        "설명입니다.",
        "C 에서 D 로 바꿨습니다.",
        "설명입니다.",
        PICK_A,
        PICK_D,
    ]


async def test_결론이_한_조각에서만_나온_나뉜_안건은_대조를_부르지_않습니다() -> None:
    generator = Agendas(reading=by_unit(None, PICK_B, None), synthesis=NO_LEAD)

    await summarize(decisions(30), generator)

    assert generator.reconciliations == []


async def test_시간을_넘긴_대조는_시간_초과로_남고_조각_결론을_그대로_합칩니다() -> None:
    generator = Agendas(
        reading=by_piece,
        synthesis=NO_LEAD,
        reconciliation=ReconciliationDraftDto((CHANGED,)),
        reconcile_pause=1,
    )
    policy = POLICY.model_copy(update={"unit_timeout_seconds": 0.05})

    summary = await summarize(decisions(14), generator, policy)

    assert (summary.reconciliations, sentences(summary)) == (
        (UnitFailure.TIMEOUT,),
        [
            "설명입니다.",
            "설명입니다.",
            "일반 배터리를 쓰기로 했습니다.",
            "손 발전기를 쓰기로 했습니다.",
        ],
    )


async def test_한_안건의_대조가_실패해도_다른_나뉜_안건의_대조는_반영됩니다() -> None:
    def reconcile(inputs: ReconciliationInputDto) -> ReconciliationDraftDto:
        if inputs.conclusions[0][1].text == PICK_A:
            raise RuntimeError("연결 실패")
        return ReconciliationDraftDto((ConclusionChangeDraftDto(1, 2, "C 에서 D 로 바꿨습니다."),))

    generator = Agendas(
        reading=by_unit(PICK_A, PICK_B, PICK_C, PICK_D),
        synthesis=NO_LEAD,
        reconciliation=reconcile,
    )

    summary = await summarize(decisions(40), generator, settler=Settler(FRONT_AND_BACK))

    assert (summary.reconciliations, summary.changed_conclusions) == (
        (UnitFailure.FAILED, None),
        1,
    )


async def test_초반에_나와_끝에_다시_다룬_결정은_중간_대안보다_종합_번호가_큽니다() -> None:
    reaffirmed = replace(
        proposal(1),
        citations=tuple(
            OriginalCitationDto(Tsid(1000 + s), CitationRole.SUPPORTS) for s in (1, 39)
        ),
    )
    generator = Agendas()
    policy = POLICY.model_copy(update={"screen_lead_candidates": False})

    await summarize(meeting(reaffirmed, proposal(2, sequence=20)), generator, policy)

    (synthesis,) = generator.syntheses
    assert [p.reference for p in synthesis.proposals] == [ref(2), ref(1)]


async def test_종합이_없으면_안건마다_근거를_가장_늦게_다룬_결론을_회의_결정으로_씁니다() -> None:
    generator = Agendas(
        reading=lambda inputs: AgendaReadingDraftDto(
            "t", (), (says("앞 결론입니다.", 1), says("나중 결론입니다.", 3)), ()
        ),
        synthesis=RuntimeError(),
    )

    summary = await summarize(decisions(3), generator)

    assert [s.text for s in summary.result.decisions] == ["나중 결론입니다."]


async def test_나뉜_안건의_대조는_서로를_기다리지_않고_함께_돕니다() -> None:
    generator = Agendas(
        reading=by_unit(PICK_A, PICK_B, PICK_C, PICK_D),
        synthesis=NO_LEAD,
        reconcile_pause=0.05,
    )

    await summarize(decisions(40), generator, settler=Settler(FRONT_AND_BACK))

    assert generator.reconcile_peak == 2


def live(*agendas: AgendaDto) -> Prior:
    """회의 중 마지막 확정이 남긴 안건 행입니다."""
    return Prior(NoteAgendasDto(20, agendas))


def kept(number: int, title: str, *members: int) -> AgendaDto:
    return AgendaDto(Tsid(500 + number), None, title, False, tuple(map(Tsid, members)))


LIVE = live(kept(1, "회의 중 일정", 1, 2, 3), kept(2, "회의 중 예산", 4, 5, 6))


def titles(summary: AgendaSummaryDto) -> list[str]:
    return [section.title for section in summary.result.sections]


async def test_확정이_빈_답으로_끝나면_회의_중_마지막_안건을_씁니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(None), prior=LIVE)

    assert titles(summary) == ["회의 중 일정", "회의 중 예산"]


async def test_확정이_빈_답으로_끝나면_안건_나누기_실패로_셉니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(None), prior=LIVE)

    assert summary.segmentation is UnitFailure.INVALID_OUTPUT


async def test_확정이_빈_답이고_직전_안건도_없으면_개수로_자릅니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(None))

    assert [(s.agenda_id, s.ref, s.title) for s in summary.result.sections] == [
        (None, "split-1", "해석 제목")
    ]


async def test_확정이_실패해도_회의_중_마지막_안건의_id_를_잇습니다() -> None:
    summary = await summarize(
        decisions(6), Agendas(), settler=Settler(RuntimeError("연결 실패")), prior=LIVE
    )

    assert [s.agenda_id for s in summary.result.sections] == [Tsid(501), Tsid(502)]


async def test_시간을_넘긴_확정은_시간_초과로_남고_회의_중_마지막_안건을_씁니다() -> None:
    summary = await summarize(
        decisions(6), Agendas(), settler=Settler(pause=1), prior=LIVE, settle_seconds=0.01
    )

    assert (summary.segmentation, titles(summary)) == (
        UnitFailure.TIMEOUT,
        ["회의 중 일정", "회의 중 예산"],
    )


async def test_안건_행을_못_읽으면_요약을_실패시켜_재시도에_맡깁니다() -> None:
    """덮어쓸 행을 모른 채 sections 를 쓰면 사람이 적은 안건과 id 를 잃습니다."""
    with pytest.raises(RuntimeError):
        await summarize(decisions(6), Agendas(), prior=Prior(RuntimeError("server 연결 실패")))


async def test_명제가_없는_회의는_사람이_적은_안건을_그대로_둡니다() -> None:
    summary = await summarize(meeting(), Agendas(), prior=live(kept(1, "예산")))

    assert [s.title for s in summary.result.sections] == ["예산"]


async def test_안건_없음_답이어도_회의_결정은_남습니다() -> None:
    summary = await summarize(decisions(3), Agendas(), settler=Settler(()))

    assert summary.result.decisions != ()


async def test_확정은_회의_중_안건과_소속이_겹치면_그_id_를_잇습니다() -> None:
    summary = await summarize(decisions(6), Agendas(), settler=Settler(TWO_AGENDAS), prior=LIVE)

    assert [(s.agenda_id, s.title) for s in summary.result.sections] == [
        (Tsid(501), "일정"),
        (Tsid(502), "예산"),
    ]


async def test_확정이_정한_제목을_해석_제목이_덮지_않습니다() -> None:
    summary = await summarize(decisions(3), Agendas())

    assert titles(summary) == ["안건 제목"]


async def test_소속이_없어진_회의_중_안건은_요약에서_빠집니다() -> None:
    settler = Settler((("예산", ()), ("일정", None)))

    summary = await summarize(decisions(3), Agendas(), settler=settler, prior=live(kept(1, "예산")))

    assert [s.title for s in summary.result.sections] == ["일정"]


async def test_어느_안건에도_없는_명제는_어느_요약_안건에도_없습니다() -> None:
    summary = await summarize(decisions(3), Agendas(), settler=Settler((("일정", (1, 2)),)))

    assert [s.members for s in summary.result.sections] == [(ref(1), ref(2))]


async def test_회의_결정은_어느_안건에도_없는_명제를_가리킬_수_있습니다() -> None:
    generator = Agendas(synthesis=DecisionSynthesisDraftDto("회의 제목", (says("정했습니다.", 3),)))

    summary = await summarize(decisions(3), generator, settler=Settler((("일정", (1, 2)),)))

    assert [s.proposals for s in summary.result.decisions] == [(ref(3),)]


async def test_요약은_마지막_발화를_확정_기준_sequence_로_싣습니다() -> None:
    summary = await summarize(decisions(3), Agendas())

    assert summary.result.as_of_sequence == 40


async def test_회의_중_확정으로_물러서면_그_확정의_sequence_를_싣습니다() -> None:
    """회의 끝을 싣으면 화면이 그 뒤 명제를 「확정이 보고도 어디에도 넣지 않은 명제」로 읽습니다."""
    summary = await summarize(decisions(6), Agendas(), settler=Settler(None), prior=LIVE)

    assert summary.result.as_of_sequence == 20


async def test_회의_중_확정이_안건_없음이었으면_실패해도_자르지_않는다() -> None:
    """「안건 없음」도 확정한 결과입니다. 확정한 적이 없을 때만 개수로 자릅니다."""
    nothing = Prior(NoteAgendasDto(20, ()))

    summary = await summarize(decisions(6), Agendas(), settler=Settler(None), prior=nothing)

    assert (summary.result.sections, summary.result.as_of_sequence) == ((), 20)


async def test_회의_중_확정이_회의_끝까지_반영했으면_다시_부르지_않는다() -> None:
    """회의 뒤에는 남은 명제만 붙이므로, 남은 것이 없으면 호출이 없습니다."""
    settler = Settler()
    done = Prior(
        NoteAgendasDto(40, (kept(1, "회의 중 일정", 1, 2, 3), kept(2, "회의 중 예산", 4, 5, 6)))
    )

    await summarize(decisions(6), Agendas(), settler=settler, prior=done)

    assert settler.requests == []

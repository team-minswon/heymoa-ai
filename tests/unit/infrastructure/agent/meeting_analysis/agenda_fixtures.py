"""요약 그래프 검사의 원본 입력·확정 대역·모델 대역입니다."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import anyio

from heymoa.application.dto.agendas import (
    AgendaDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleRequestDto,
)
from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto, AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
    SourceReadDto,
)
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.analysis.agenda_graph import (
    AgendaSummaryGenerator,
    LangGraphAgendaSummarizer,
)
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

SUMMARY_PHRASES = SummaryPhrases.from_phrases(load_policies().phrases, Language.KO)
POLICY = load_policies().meeting_analysis.agenda_summary.model_copy(
    update={"unit_timeout_seconds": 1, "max_concurrency": 4}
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


def _reading(inputs: AgendaReadingInputDto) -> AgendaProseDraftDto:
    return AgendaProseDraftDto("해석 제목", "핵심 요약입니다.", (1,))


@dataclass
class Generator:
    reading: Callable[[AgendaReadingInputDto], AgendaProseDraftDto] | Exception = _reading
    overview: MeetingOverviewDraftDto | Exception = MeetingOverviewDraftDto(
        "회의 제목", "회의 내용을 정리합니다."
    )
    pause: float = 0
    slow: frozenset[int] = frozenset()
    readings: list[AgendaReadingInputDto] = field(default_factory=list)
    overviews: list[MeetingOverviewInputDto] = field(default_factory=list)
    finished: list[int] = field(default_factory=list)
    finished_before_overview: tuple[int, ...] = ()
    active: int = 0
    peak: int = 0

    async def read_prose(self, inputs: AgendaReadingInputDto, run_id: Tsid) -> AgendaProseDraftDto:
        order = len(self.readings)
        self.readings.append(inputs)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await anyio.sleep(self.pause)
            if order in self.slow:
                await anyio.sleep(self.pause)
            if isinstance(self.reading, Exception):
                raise self.reading
            return self.reading(inputs)
        finally:
            self.active -= 1
            self.finished.append(order)

    async def write_overview(
        self, inputs: MeetingOverviewInputDto, run_id: Tsid
    ) -> MeetingOverviewDraftDto:
        self.overviews.append(inputs)
        self.finished_before_overview = tuple(self.finished)
        if isinstance(self.overview, Exception):
            raise self.overview
        return self.overview


type Settled = tuple[tuple[str, tuple[int, ...] | None], ...]
ALL: Settled = (("안건 제목", None),)
TWO_AGENDAS: Settled = (("일정", (1, 2, 3)), ("예산", (4, 5, 6)))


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
    generator: AgendaSummaryGenerator,
    policy: AgendaSummaryPolicy = POLICY,
    settler: Settler | None = None,
    prior: Prior | None = None,
    *,
    settle_seconds: float = 1,
) -> LangGraphAgendaSummarizer:
    # 실시간 끝 마무리 기다림은 test_handoff_wait 가 봅니다. 여기서는 실제 시간을 기다리지 않습니다
    agendas = load_policies().agendas.model_copy(update={"handoff_wait_seconds": 0})
    settlement = MeetingAgendaSettlement(prior or Prior(), settler or Settler(), agendas)
    return LangGraphAgendaSummarizer(
        generator, policy, settlement, settle_seconds, summary=SUMMARY_PHRASES
    )


async def summarize(
    inputs: MeetingInputDto,
    generator: AgendaSummaryGenerator,
    policy: AgendaSummaryPolicy = POLICY,
    settler: Settler | None = None,
    prior: Prior | None = None,
    *,
    settle_seconds: float = 1,
) -> AgendaSummaryDto:
    built = summarizer(generator, policy, settler, prior, settle_seconds=settle_seconds)
    return await built.summarize_agendas(inputs, Tsid(9))


def live(*agendas: AgendaDto) -> Prior:
    """회의 중 마지막 확정이 남긴 안건 행입니다."""
    return Prior(NoteAgendasDto(20, agendas))


def kept(number: int, title: str, *members: int) -> AgendaDto:
    return AgendaDto(Tsid(500 + number), None, title, False, tuple(map(Tsid, members)))


def titles(summary: AgendaSummaryDto) -> list[str]:
    return [section.title for section in summary.result.sections]

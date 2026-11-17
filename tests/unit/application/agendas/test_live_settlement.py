"""회의 중 확정: 빈 답은 쓰지 않고, 회의 종료는 올리고, 색인 실패는 쓰기를 되돌리지 않습니다."""

from datetime import UTC, datetime

import pytest

from heymoa.application.dto.agendas import (
    AgendaDto,
    DueNoteDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettledAgendaDto,
    SettleRequestDto,
)
from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import AgendaIndex, NoteMeetingEndedError
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_context import FakeLiveRuns, FakeLiveSource

NOTE = new_tsid()
P1, P2 = new_tsid(), new_tsid()
BUDGET = new_tsid()
DUE = DueNoteDto(NOTE, 8, 2)
PRIOR = NoteAgendasDto(1, (AgendaDto(BUDGET, None, "예산", False, (P1,)),))
ANSWER = SettleAnswerDto((SettledAgendaDto(1, "예산", False),), ((P1, 1), (P2, 1)))
SAVED = NoteAgendasDto(2, (AgendaDto(BUDGET, None, "예산", False, (P1, P2)),))


class _Agendas:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.saved: list[NoteAgendasDto] = []

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        return PRIOR

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        if self.error is not None:
            raise self.error
        self.saved.append(agendas)
        return SAVED


class _Settler:
    def __init__(self, answer: SettleAnswerDto | None) -> None:
        self.answer = answer
        self.requests: list[SettleRequestDto] = []

    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        self.requests.append(request)
        return self.answer


class _Index(AgendaIndex):
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.saved: list[NoteAgendasDto] = []

    async def save_titles(self, note_id: Tsid, agendas: NoteAgendasDto) -> None:
        if self.error is not None:
            raise self.error
        self.saved.append(agendas)


class _Source(FakeLiveSource):
    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        segments = tuple(
            CommittedSegmentDto(new_tsid(), s, f"발화 {s}", datetime(2026, 10, 12, tzinfo=UTC))
            for s in range(after_sequence + 1, 3)
        )
        return SegmentPageDto(note_id, False, None, segments)


def _runs(*, empty: bool = False) -> FakeLiveRuns:
    return FakeLiveRuns(
        LiveSnapshotDto(
            note_id=NOTE,
            meeting_ended=False,
            max_sequence=2,
            boundary_sequence=None,
            from_sequence=2,
            to_sequence=2,
            context_from_sequence=None,
            window=(),
            batch=(UtteranceDto(new_tsid(), 2, "발화 2", None),),
            proposals=()
            if empty
            else (
                ProposalDto(P1, 1, ProposalKind.DECISION, "예산을 줄인다", False, 1, 1),
                ProposalDto(P2, 1, ProposalKind.ACTION_ITEM, "견적을 받는다", False, 2, 2),
            ),
        )
    )


def _flow(
    agendas: _Agendas,
    settler: _Settler,
    index: _Index | None = None,
    policy: AgendaSettlePolicy | None = None,
    closing: _Settler | None = None,
) -> LiveAgendaSettlement:
    return LiveAgendaSettlement(
        agendas,
        _runs(),
        TranscriptTexts(_Source()),
        settler,
        closing or _Settler(None),
        index or _Index(),
        policy or load_policies().agendas,
    )


def _fresh_until(count: int) -> AgendaSettlePolicy:
    return load_policies().agendas.model_copy(update={"fresh_until_proposals": count})


async def test_빈_답으로_끝나면_server_에_쓰지_않는다() -> None:
    agendas = _Agendas()

    await _flow(agendas, _Settler(None)).settle_note(DUE)

    assert agendas.saved == []


async def test_그사이_회의가_끝나면_종료를_올린다() -> None:
    """일꾼이 이것을 「확정 완료」로 받아 묶음 수를 남깁니다. 삼키면 일꾼이 실패와 구별하지 못합니다."""
    flow = _flow(_Agendas(NoteMeetingEndedError()), _Settler(ANSWER))

    with pytest.raises(NoteMeetingEndedError):
        await flow.settle_note(DUE)


async def test_색인이_실패해도_server_가_받은_안건을_돌려준다() -> None:
    flow = _flow(_Agendas(), _Settler(ANSWER), _Index(RuntimeError("embedding down")))

    assert await flow.settle_note(DUE) == SAVED


async def test_색인에는_server_가_id_를_매긴_안건을_넣는다() -> None:
    """확정 직후의 묶음은 새 안건이 임시 참조뿐이라 색인에 못 들어갑니다."""
    index = _Index()

    await _flow(_Agendas(), _Settler(ANSWER), index).settle_note(DUE)

    assert index.saved == [SAVED]


async def test_명제가_문턱보다_적으면_출발점_없이_새로_확정한다() -> None:
    settler = _Settler(ANSWER)

    await _flow(_Agendas(), settler, policy=_fresh_until(3)).settle_note(DUE)

    assert settler.requests[0].prior_titles == ()


async def test_명제가_문턱에_닿으면_직전_안건에서_이어_확정한다() -> None:
    settler = _Settler(ANSWER)

    await _flow(_Agendas(), settler, policy=_fresh_until(2)).settle_note(DUE)

    assert settler.requests[0].prior_titles == (("예산", False),)


async def test_끝_마무리는_전사_전체를_싣는다() -> None:
    closing = _Settler(ANSWER)

    await _flow(_Agendas(), _Settler(None), closing=closing).settle_closing(DUE)

    assert closing.requests[0].transcript == ((1, "발화 1"), (2, "발화 2"))


async def test_끝_마무리는_명제를_전부_새로_싣는다() -> None:
    closing = _Settler(ANSWER)

    await _flow(_Agendas(), _Settler(None), closing=closing).settle_closing(DUE)

    assert [p.id for p in closing.requests[0].proposals] == [P1, P2]


async def test_끝_마무리는_직전_안건_id_를_잇는다() -> None:
    settled = await _flow(_Agendas(), _Settler(None), closing=_Settler(ANSWER)).settle_closing(DUE)

    assert settled is not None and settled.agendas[0].agenda_id == BUDGET


async def test_끝_마무리는_회의_중_호출을_부르지_않는다() -> None:
    live = _Settler(ANSWER)

    await _flow(_Agendas(), live, closing=_Settler(ANSWER)).settle_closing(DUE)

    assert live.requests == []


async def test_끝_마무리는_열린_명제가_없으면_호출하지_않는다() -> None:
    """명제 없이 전사만 보내면 소속 없는 안건만 돌아옵니다."""
    closing = _Settler(ANSWER)
    flow = LiveAgendaSettlement(
        _Agendas(),
        _runs(empty=True),
        TranscriptTexts(_Source()),
        _Settler(None),
        closing,
        _Index(),
        load_policies().agendas,
    )

    await flow.settle_closing(DUE)

    assert closing.requests == []

from typing import cast

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import AgendaSettler, NoteAgendas
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().agendas.model_copy(update={"handoff_wait_seconds": 30, "poll_seconds": 5})
END = 100


class _Agendas(NoteAgendas):
    def __init__(self, *rows: NoteAgendasDto) -> None:
        self.rows = list(rows)

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        return self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        return agendas


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def _settlement(agendas: _Agendas) -> MeetingAgendaSettlement:
    clock = _Clock()
    return MeetingAgendaSettlement(
        agendas, cast(AgendaSettler, None), POLICY, sleep=clock.sleep, monotonic=clock.monotonic
    )


async def test_실시간_마무리가_회의_끝까지_반영되면_그_행을_쓴다() -> None:
    late = NoteAgendasDto(END, ())
    agendas = _Agendas(NoteAgendasDto(60, ()), NoteAgendasDto(80, ()), late)
    assert await _settlement(agendas).wait_prior(new_tsid(), END) == late


async def test_시간_안에_안_오면_그때의_행으로_물러선다() -> None:
    stale = NoteAgendasDto(60, ())
    assert await _settlement(_Agendas(stale)).wait_prior(new_tsid(), END) == stale


class _ReadOnce(_Agendas):
    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        if not self.rows:
            raise AssertionError("기다리지 않는 정책인데 다시 읽었습니다")
        return self.rows.pop()


async def test_기다리는_시간이_0_이면_한_번만_읽는다() -> None:
    """기본값 0 은 server 가 끝 마무리를 받기 전의 배포입니다. 회의 뒤 확정을 늦추지 않습니다."""
    stale = NoteAgendasDto(60, ())
    clock = _Clock()
    settlement = MeetingAgendaSettlement(
        _ReadOnce(stale),
        cast(AgendaSettler, None),
        POLICY.model_copy(update={"handoff_wait_seconds": 0}),
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    assert await settlement.wait_prior(new_tsid(), END) == stale

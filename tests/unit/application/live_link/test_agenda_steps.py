"""안건 thread 의 걸음: 같은 요청에 같은 답이 오는 실패는 소비하고, 일시 장애만 올립니다."""

from typing import cast

import pytest

from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.agendas import (
    LinkQueue,
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.application.services.live_link.agenda_link import AgendaLinkSteps
from heymoa.infrastructure.policies.loading import load_policies

NOTE = DueNoteDto(new_tsid(), 8, 120)
AGENDAS = NoteAgendasDto(120, ())


class _Failing:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def settle(self, note: DueNoteDto) -> NoteAgendasDto | None:
        raise self.error

    async def settle_closing(self, note: DueNoteDto) -> NoteAgendasDto | None:
        raise self.error

    async def apply(self, note_id: object, agendas: NoteAgendasDto) -> NoteAgendasDto:
        raise self.error


def _steps(error: Exception) -> AgendaLinkSteps:
    settlement = cast(LiveAgendaSettlement, _Failing(error))
    return AgendaLinkSteps(settlement, cast(LinkQueue, None), load_policies().agendas)


async def test_확정이_거절되면_빈_결과로_소비한다() -> None:
    """거절은 일시 장애의 하위라 따로 가리지 않으면 같은 구간을 끝없이 다시 합니다."""
    step = await _steps(NoteAgendasRejectedError("400")).settle(NOTE)
    assert (step.agendas, step.consumed) == (None, "NoteAgendasRejectedError")


async def test_확정_중_일시_장애는_올린다() -> None:
    with pytest.raises(NoteAgendasError):
        await _steps(NoteAgendasError("503")).settle(NOTE)


async def test_쓰기가_거절되면_소비하고_거짓이다() -> None:
    step = await _steps(NoteAgendasRejectedError("400")).apply(NOTE.note_id, AGENDAS)
    assert (step.applied, step.consumed) == (False, "NoteAgendasRejectedError")


async def test_회의가_끝나_쓰지_못하면_소비하고_거짓이다() -> None:
    """회의 뒤 확정이 그 자리를 맡으므로 회의 중 쓰기를 다시 하지 않습니다."""
    step = await _steps(NoteMeetingEndedError()).apply(NOTE.note_id, AGENDAS)
    assert (step.applied, step.consumed) == (False, None)


async def test_쓰기의_일시_장애는_올린다() -> None:
    with pytest.raises(NoteAgendasError):
        await _steps(NoteAgendasError("503")).apply(NOTE.note_id, AGENDAS)


async def test_끝_마무리의_일시_장애는_다시_하지_않고_소비한다() -> None:
    """긴 회의의 전사 전체가 시한을 넘기면 다시 해도 넘깁니다. 회의 뒤 확정이 받칩니다."""
    ended = DueNoteDto(NOTE.note_id, 8, 120, ended=True)
    step = await _steps(TimeoutError()).settle(ended)
    assert (step.agendas, step.consumed) == (None, "TimeoutError")

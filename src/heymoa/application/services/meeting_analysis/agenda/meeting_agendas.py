"""회의 뒤 안건을 확정합니다. 요약과 회의 간 안건 이어짐이 같은 확정 결과를 씁니다."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, nullcontext

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    ProposalTimeline,
    SettledAgendas,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.agendas.meeting_settlement import (
    MeetingAgendaSettlement,
    covers_sequence,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import to_unit_failure
from heymoa.application.services.meeting_analysis.agenda.agendas import (
    build_agendas,
    build_settled_agendas,
)

__all__ = ["attempt_unit", "load_meeting_agendas", "settle_meeting_agendas"]


async def settle_meeting_agendas(
    settlement: MeetingAgendaSettlement,
    inputs: MeetingInputDto,
    run_id: Tsid,
    seconds: float,
    policy: AgendaSummaryPolicy,
    call_limit: AbstractAsyncContextManager[object] | None = None,
) -> SettledAgendas:
    """회의 뒤 확정으로 안건과 소속을 정합니다. 명제가 없는 회의는 확정을 부르지 않고 회의 중 마지막 확정을 씁니다.

    확정에 실패하면 회의 중 마지막 확정을, 그것도 없으면 개수로 자른 구간을 씁니다. 안건 행을 읽지 못하면
    예외를 그대로 올립니다.
    """
    timeline = ProposalTimeline.of(inputs)
    end = max((u.sequence for u in inputs.utterances), default=0)
    if timeline.ordered:
        prior = await settlement.wait_prior(inputs.note_id, end)
    else:
        prior = await settlement.load_prior(inputs.note_id)

    async def run() -> NoteAgendasDto:
        settled = await settlement.settle_agendas(prior, inputs, end, str(run_id))
        if settled is None:
            raise ValueError("회의 뒤 안건 확정이 빈 답으로 끝났습니다")
        return settled

    settled, failure = (None, None)
    if covers_sequence(prior, end):
        settled = prior
    elif timeline.ordered:
        settled, failure = await attempt_unit(run, seconds, call_limit)
    return SettledAgendas(
        _pick_agendas(timeline, settled, prior, policy), failure, _as_of(settled, prior, end)
    )


async def load_meeting_agendas(
    settlement: MeetingAgendaSettlement, inputs: MeetingInputDto, policy: AgendaSummaryPolicy
) -> SettledAgendas:
    """저장된 안건 행을 확정 없이 읽습니다."""
    timeline = ProposalTimeline.of(inputs)
    prior = await settlement.load_prior(inputs.note_id)
    end = max((u.sequence for u in inputs.utterances), default=0)
    return SettledAgendas(
        _pick_agendas(timeline, None, prior, policy), None, _as_of(None, prior, end)
    )


async def attempt_unit[T](
    call: Callable[[], Awaitable[T]],
    seconds: float,
    call_limit: AbstractAsyncContextManager[object] | None = None,
) -> tuple[T | None, UnitFailure | None]:
    """호출 자리를 얻은 뒤 단위 기한을 시작합니다.

    Returns:
        단위의 값입니다. 실패하면 값 대신 사유입니다.
    """
    try:
        capacity = call_limit if call_limit is not None else nullcontext()
        async with capacity, asyncio.timeout(seconds):
            return await call(), None
    except MeetingModelBlockedError:
        raise
    except Exception as error:  # noqa: BLE001
        return None, to_unit_failure(error)


def _pick_agendas(
    timeline: ProposalTimeline,
    settled: NoteAgendasDto | None,
    prior: NoteAgendasDto,
    policy: AgendaSummaryPolicy,
) -> Agendas:
    """회의 뒤 확정 → 회의 중 마지막 확정 → 개수로 자른 구간 순으로 안건을 고릅니다."""
    chosen = settled or (prior if prior.as_of_sequence is not None else None)
    if chosen is None:
        return build_agendas(timeline, policy)
    return build_settled_agendas(timeline, chosen)


def _as_of(settled: NoteAgendasDto | None, prior: NoteAgendasDto, end: int) -> int:
    """안건 결과가 기준으로 삼은 sequence 를 고릅니다. 회의 중 확정으로 물러섰으면 그 확정의 sequence 입니다."""
    if settled is not None:
        return settled.as_of_sequence or end
    if prior.as_of_sequence is not None:
        return prior.as_of_sequence
    return end

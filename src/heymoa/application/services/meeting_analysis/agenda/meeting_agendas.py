"""회의 뒤 안건 확정입니다. 요약과 회의 간 안건 이어짐이 같은 확정 결과를 씁니다.

안건 이어짐이 가리키는 새 안건 ref 는 같은 요청 SUMMARY 의 sections ref 와 같아야 해서, 확정은 한 번만 하고
그 결과를 둘이 나눠 받습니다. 확정이 실패하면 회의 중 마지막 확정을, 그것도 없으면 개수로 자른 구간을 씁니다.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import to_unit_failure
from heymoa.application.services.meeting_analysis.agenda.agendas import (
    Agendas,
    ProposalTimeline,
    build_agendas,
    build_settled_agendas,
)

__all__ = ["SettledAgendas", "attempt_unit", "load_meeting_agendas", "settle_meeting_agendas"]


@dataclass(frozen=True, slots=True)
class SettledAgendas:
    agendas: Agendas
    segmentation: UnitFailure | None
    """회의 뒤 확정이 실패해 물러섰으면 그 사유입니다."""
    as_of: int
    """고른 안건이 실제로 반영한 발화입니다."""


async def settle_meeting_agendas(
    settlement: MeetingAgendaSettlement,
    inputs: MeetingInputDto,
    run_id: Tsid,
    seconds: float,
    policy: AgendaSummaryPolicy,
) -> SettledAgendas:
    """회의 뒤 확정으로 안건과 소속을 정합니다. 명제가 없는 회의는 확정을 부르지 않고 회의 중 마지막 확정을 씁니다.

    안건 행을 못 읽으면 전파해 분석을 기존 재시도에 맡깁니다. 덮어쓸 행을 모른 채 쓰면 안건 id 를 잃습니다.
    """
    timeline = ProposalTimeline.of(inputs)
    end = max((u.sequence for u in inputs.utterances), default=0)
    prior = await settlement.load_prior(inputs.note_id)

    async def run() -> NoteAgendasDto:
        settled = await settlement.settle_agendas(prior, inputs, end, str(run_id))
        if settled is None:
            raise ValueError("회의 뒤 안건 확정이 빈 답으로 끝났습니다")
        return settled

    settled, failure = (None, None)
    if timeline.ordered:
        settled, failure = await attempt_unit(run, seconds)
    return SettledAgendas(
        _pick_agendas(timeline, settled, prior, policy), failure, _as_of(settled, prior, end)
    )


async def load_meeting_agendas(
    settlement: MeetingAgendaSettlement, inputs: MeetingInputDto, policy: AgendaSummaryPolicy
) -> SettledAgendas:
    """저장된 안건 행을 확정 없이 읽습니다. 같은 노트의 SUMMARY 가 이미 행을 바꾼 뒤 RELATIONS 만 다시 도는 요청이 씁니다."""
    timeline = ProposalTimeline.of(inputs)
    prior = await settlement.load_prior(inputs.note_id)
    end = max((u.sequence for u in inputs.utterances), default=0)
    return SettledAgendas(
        _pick_agendas(timeline, None, prior, policy), None, _as_of(None, prior, end)
    )


async def attempt_unit[T](
    call: Callable[[], Awaitable[T]], seconds: float
) -> tuple[T | None, UnitFailure | None]:
    """호출 단위 하나를 시간 상한 안에서 돌립니다. 실패하면 값 대신 사유를 돌려줍니다."""
    try:
        async with asyncio.timeout(seconds):
            return await call(), None
    except Exception as error:  # noqa: BLE001 — 단위 하나의 실패는 대체 결과로 멈추고 나머지는 계속 돕니다.
        return None, to_unit_failure(error)


def _pick_agendas(
    timeline: ProposalTimeline,
    settled: NoteAgendasDto | None,
    prior: NoteAgendasDto,
    policy: AgendaSummaryPolicy,
) -> Agendas:
    """회의 뒤 확정 → 회의 중 마지막 확정 → 개수로 자른 구간 순으로 고릅니다.

    회의 중 확정이 「안건 없음」으로 끝났어도 확정한 결과이므로 그대로 씁니다. 확정한 적이 없을 때만 자릅니다.
    """
    chosen = settled or (prior if prior.as_of_sequence is not None else None)
    if chosen is None:
        return build_agendas(timeline, policy)
    return build_settled_agendas(timeline, chosen, policy)


def _as_of(settled: NoteAgendasDto | None, prior: NoteAgendasDto, end: int) -> int:
    """회의 중 확정으로 물러섰으면 그 확정의 sequence 입니다.

    회의 끝을 실으면 화면이 그 뒤 명제를 「확정이 보고도 어디에도 넣지 않은 명제」로 읽습니다.
    """
    if settled is not None:
        return settled.as_of_sequence or end
    if prior.as_of_sequence is not None:
        return prior.as_of_sequence
    return end

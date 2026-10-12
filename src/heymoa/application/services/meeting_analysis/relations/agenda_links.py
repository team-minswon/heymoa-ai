"""회의 간 안건 이어짐의 순서와 정책입니다. 이번 회의 안건마다 제목이 가까운 앞선 안건을 골라 묶음 호출로 판정합니다.

판정 지시문은 안건 하나를 한 호출로 잰 실험 구성 그대로이고, 호출 수를 줄이려 이번 안건 여럿을 한 호출에 묶습니다
(10-12 사용자 결정). 후보를 임베딩 상위 3 으로 자르면 이어진 쌍의 40% 를 놓쳐서 정책 값(10)만큼 넓게 둡니다.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkDto,
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import AgendaSegment
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy

__all__ = [
    "AgendaLinkCall",
    "HereAgenda",
    "PriorAgenda",
    "agenda_link_calls",
    "agenda_links_from",
    "here_agendas",
    "prior_agendas",
    "sketch_text",
]


@dataclass(frozen=True, slots=True)
class HereAgenda:
    """이번 회의 안건입니다. 이어 쓰는 안건이면 id, 새 안건이면 같은 요청의 ref 로 가리킵니다."""

    agenda_id: Tsid | None
    ref: str | None
    sketch: AgendaSketchDto


@dataclass(frozen=True, slots=True)
class PriorAgenda:
    note_id: Tsid
    started_at: datetime
    """앞선 노트의 시작 시각입니다. 이어짐 여럿 가운데 바로 앞 회의의 것을 고를 때 씁니다."""
    agenda_id: Tsid
    sketch: AgendaSketchDto


@dataclass(frozen=True, slots=True)
class AgendaLinkCall:
    """호출 하나의 입력과, 그 입력의 번호를 안건으로 되돌릴 표입니다."""

    inputs: AgendaLinkInputDto
    heres: tuple[HereAgenda, ...]
    pool: tuple[PriorAgenda, ...]


def here_agendas(
    segments: Sequence[AgendaSegment], inputs: MeetingInputDto, policy: MeetingLinksPolicy
) -> tuple[HereAgenda, ...]:
    """이번 안건을 판정 입력 모양으로 옮깁니다. 제목이 없는(개수로 자른) 안건과 소속이 빈 안건은 뺍니다."""
    by_ref = {p.reference: p for p in inputs.proposals}
    found = []
    for segment in segments:
        lines = tuple(
            f"({by_ref[m].kind.value}) {by_ref[m].content}"
            for m in segment.proposals
            if m in by_ref
        )[: policy.agenda_members]
        if segment.title and lines:
            found.append(
                HereAgenda(segment.agenda_id, segment.ref, AgendaSketchDto(segment.title, lines))
            )
    return tuple(found)


def prior_agendas(
    notes: Sequence[PriorNoteDto], policy: MeetingLinksPolicy
) -> tuple[PriorAgenda, ...]:
    """앞선 노트의 확정 안건을 소속 명제 본문으로 그립니다. 안건 행이 없는 옛 노트는 빠집니다."""
    found = []
    for note in notes:
        content = {p.reference.id: p for p in note.proposals}
        for agenda in note.agendas:
            lines = tuple(
                f"({content[i].kind.value}) {content[i].content}"
                for i in agenda.proposal_ids
                if i in content
            )[: policy.agenda_members]
            found.append(
                PriorAgenda(
                    note.note_id, note.started_at, agenda.id, AgendaSketchDto(agenda.title, lines)
                )
            )
    return tuple(found)


def sketch_text(sketch: AgendaSketchDto) -> str:
    """후보를 고르는 임베딩에 넣는 글입니다. 제목과 소속 명제를 잇습니다."""
    return f"{sketch.title}. " + " ".join(sketch.lines)


def agenda_link_calls(
    heres: Sequence[HereAgenda],
    priors: Sequence[PriorAgenda],
    here_vectors: Sequence[Sequence[float]],
    prior_vectors: Sequence[Sequence[float]],
    policy: MeetingLinksPolicy,
) -> tuple[AgendaLinkCall, ...]:
    """이번 안건마다 가까운 앞선 안건을 정책 수만큼 고르고, 이번 안건을 정책 수씩 묶어 호출로 나눕니다."""
    if not heres or not priors:
        return ()
    ranked = [_nearest(vector, prior_vectors, policy.agenda_candidates) for vector in here_vectors]
    size = policy.agenda_batch
    count = math.ceil(len(heres) / size)
    return tuple(
        _call(heres[n * size : (n + 1) * size], ranked[n * size : (n + 1) * size], priors)
        for n in range(count)
    )


def agenda_links_from(
    call: AgendaLinkCall, drafts: Sequence[AgendaLinkDraftDto]
) -> tuple[AgendaLinkDto, ...]:
    """이번 안건마다 이어짐으로 답한 후보 가운데 바로 앞 안건 하나만 냅니다(10-12 사용자 결정).

    가장 최근 회의의 안건을 고르고, 같은 회의 안에서는 임베딩이 가까운 것(후보 순서가 앞선 것)을 고릅니다.
    화면은 안건마다 「〈회의〉에서 이어짐」 한 줄이고, 바로 앞 안건만 가리켜야 따라가면 흐름 전체가 이어집니다.
    """
    best: dict[int, int] = {}
    for draft in drafts:
        if not draft.linked or not 0 <= draft.here < len(call.heres):
            continue
        candidates = call.inputs.heres[draft.here].candidates
        if draft.candidate not in candidates:
            continue
        current = best.get(draft.here)
        if current is None or _order(call, candidates, draft.candidate) < _order(
            call, candidates, current
        ):
            best[draft.here] = draft.candidate
    links = []
    for index in sorted(best):
        here, prior = call.heres[index], call.pool[best[index]]
        links.append(AgendaLinkDto(prior.note_id, prior.agenda_id, here.agenda_id, here.ref))
    return tuple(links)


def _order(call: AgendaLinkCall, candidates: tuple[int, ...], candidate: int) -> tuple[float, int]:
    """최근 회의가 앞이고, 같은 회의면 후보 순서(임베딩이 가까운 순)가 앞입니다."""
    return (-call.pool[candidate].started_at.timestamp(), candidates.index(candidate))


def _call(
    heres: Sequence[HereAgenda], ranked: Sequence[tuple[int, ...]], priors: Sequence[PriorAgenda]
) -> AgendaLinkCall:
    """묶음이 보는 앞선 안건만 처음 나온 순서로 모아 번호를 매깁니다."""
    pool: dict[int, int] = {}
    for found in ranked:
        for index in found:
            pool.setdefault(index, len(pool))
    inputs = AgendaLinkInputDto(
        tuple(
            AgendaLinkHereDto(here.sketch, tuple(pool[i] for i in found))
            for here, found in zip(heres, ranked, strict=True)
        ),
        tuple(priors[i].sketch for i in pool),
    )
    return AgendaLinkCall(inputs, tuple(heres), tuple(priors[i] for i in pool))


def _nearest(vector: Sequence[float], others: Sequence[Sequence[float]], k: int) -> tuple[int, ...]:
    scores = sorted(
        (
            (sum(a * b for a, b in zip(vector, other, strict=True)), n)
            for n, other in enumerate(others)
        ),
        reverse=True,
    )
    return tuple(n for _, n in scores[:k])

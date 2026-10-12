"""회의 뒤 안건 확정이 정한 안건 배치입니다. 요약·회의 간 안건 이어짐이 port 너머로 함께 받습니다."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["AgendaSegment", "AgendaUnit", "Agendas", "ProposalTimeline", "SettledAgendas"]

type _Moment = tuple[float, float, Tsid]
"""명제 하나를 마지막·처음 인용 발화 sequence 와 id 로 견주는 열쇠입니다."""

_UNCITED = float("inf")


@dataclass(frozen=True, slots=True)
class ProposalTimeline:
    """철회를 뺀 명제가 회의에서 처음·마지막으로 다뤄진 발화입니다. 인용 발화가 없는 명제는 맨 뒤입니다.

    안건 경계는 처음 다룬 순서(`ordered`)로 자르고, "뒤에 정한 것이 최종" 을 묻는 결정 종합·조각 결론 대조는
    마지막으로 다룬 순서(`last_key`)로 번호를 매깁니다. 초반에 나와 끝에 다시 확정한 결정이 중간의 대안보다
    뒤에 서게 하려는 것입니다.
    """

    ordered: tuple[MeetingProposalDto, ...]
    """처음 다룬 순서입니다. 같으면 id 순입니다. 경계 번호가 이 순서를 가리킵니다."""
    spans: Mapping[ProposalReferenceDto, tuple[float, float]]
    """명제마다 (처음, 마지막) 인용 발화 sequence 입니다."""

    @classmethod
    def of(cls, inputs: MeetingInputDto) -> "ProposalTimeline":
        sequences = {u.id: u.sequence for u in inputs.utterances}
        spans: dict[ProposalReferenceDto, tuple[float, float]] = {}
        for proposal in inputs.current_items:
            cited = [sequences[c.segment_id] for c in proposal.citations]
            spans[proposal.reference] = (min(cited), max(cited)) if cited else (_UNCITED, _UNCITED)
        ordered = sorted(
            inputs.current_items, key=lambda p: (spans[p.reference][0], p.reference.id)
        )
        return cls(tuple(ordered), spans)

    def last_key(self, references: Iterable[ProposalReferenceDto]) -> _Moment:
        """참조 가운데 가장 늦게 다룬 명제의 열쇠입니다. 마지막·처음 인용 발화, id 순으로 견줍니다."""
        return max((self.spans[r][1], self.spans[r][0], r.id) for r in references)


@dataclass(frozen=True, slots=True)
class AgendaSegment:
    """안건 하나와 그 소속 명제입니다. 명제는 첫 인용 발화 순입니다."""

    title: str | None
    """확정이 정한 제목입니다. 확정 대신 개수로 잘랐으면 None 입니다."""
    agenda_id: Tsid | None
    """이어 쓰는 안건의 id 입니다. 새 안건과 개수로 자른 구간은 None 입니다."""
    ref: str | None
    """새 안건의 요청 안 임시 참조입니다."""
    completed: bool
    proposals: tuple[ProposalReferenceDto, ...]
    """비어 있을 수 있습니다 — 사람이 회의 전에 적었고 회의에서 다루지 않은 안건입니다."""


@dataclass(frozen=True, slots=True)
class AgendaUnit:
    """해석 호출 하나에 싣는 명제입니다. 안건 하나 안의 발화 순 연속 조각입니다."""

    agenda: int
    """이 조각이 속한 안건의 1 기반 순번입니다."""
    proposals: tuple[ProposalReferenceDto, ...]


@dataclass(frozen=True, slots=True)
class Agendas:
    segments: tuple[AgendaSegment, ...]
    units: tuple[AgendaUnit, ...]
    proposals: Mapping[ProposalReferenceDto, MeetingProposalDto]
    """안건에 놓인 명제입니다. 해석 입력과 대체 결과가 참조로 본문을 찾습니다."""
    timeline: ProposalTimeline


@dataclass(frozen=True, slots=True)
class SettledAgendas:
    agendas: Agendas
    segmentation: UnitFailure | None
    """회의 뒤 확정이 실패해 물러섰으면 그 사유입니다."""
    as_of: int
    """고른 안건이 실제로 반영한 발화입니다."""

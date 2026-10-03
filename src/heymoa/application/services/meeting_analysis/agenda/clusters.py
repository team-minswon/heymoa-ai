"""명제 조회입니다. 안건 경계와 요약 골격이 명제의 종류·상태·첫 인용 발화를 같은 규칙으로 읽습니다."""

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

__all__ = ["ClusterItems"]

_LAST = float("inf")


class ClusterItems:
    """철회를 뺀 분석 항목과, 정렬·판정에 쓰는 조회입니다."""

    def __init__(self, inputs: MeetingInputDto) -> None:
        self._items: dict[ProposalReferenceDto, MeetingProposalDto] = {
            item.reference: item for item in inputs.current_items
        }
        self._sequences = {u.id: u.sequence for u in inputs.utterances}

    @property
    def nodes(self) -> tuple[ProposalReferenceDto, ...]:
        return tuple(self._items)

    def kind(self, reference: ProposalReferenceDto) -> ProposalKind:
        return self._items[reference].kind

    def status(self, reference: ProposalReferenceDto) -> ProposalStatus:
        return self._items[reference].status

    def sequence_of(self, segment_id: Tsid) -> int:
        return self._sequences.get(segment_id, 0)

    def first_sequence(self, reference: ProposalReferenceDto) -> float:
        item = self._items[reference]
        return min((self._sequences[c.segment_id] for c in item.citations), default=_LAST)

    @property
    def resolved_links(self) -> tuple[tuple[ProposalReferenceDto, ProposalReferenceDto], ...]:
        """원장이 표시한 (질문, 해결 명제) 링크입니다. 양 끝이 다 분석 항목일 때만 엣지입니다."""
        return tuple(
            (item.resolves, item.reference)
            for item in self._items.values()
            if item.resolves is not None and item.resolves in self._items
        )

    def agenda_sequence(self, reference: ProposalReferenceDto) -> int | None:
        first = self.first_sequence(reference)
        return None if first == _LAST else int(first)

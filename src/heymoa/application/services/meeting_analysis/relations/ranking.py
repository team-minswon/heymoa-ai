"""혼자인 명제가 이어 붙을 대표를 실시간 명제 색인과 같은 RRF 순위로 세웁니다. 모델 호출은 없습니다."""

from collections.abc import Sequence

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.refinement import RelationClusterDto
from heymoa.application.interfaces.proposal_index import ProposalScoreDto, RelatedQueryDto
from heymoa.application.policies.classification import RetrievalPolicy
from heymoa.application.services.live.retrieval import rank_proposals
from heymoa.application.services.meeting_analysis.agenda.clusters import ClusterItems

__all__ = ["rank_representatives", "related_probes"]


def related_probes(
    inputs: MeetingInputDto, alone: Sequence[ProposalReferenceDto]
) -> tuple[RelatedQueryDto, ...]:
    """혼자인 명제마다 색인에 물을 질의입니다. 명제 본문과 근거 발화로, 실시간 관계와 같은 모양입니다."""
    by_reference = {item.reference: item for item in inputs.current_items}
    text = {u.id: u.text for u in inputs.utterances}
    return tuple(
        RelatedQueryDto(
            reference.id,
            " ".join(
                (
                    by_reference[reference].content,
                    *(text.get(c.segment_id, "") for c in by_reference[reference].citations),
                )
            ).strip(),
        )
        for reference in alone
    )


def rank_representatives(
    inputs: MeetingInputDto,
    alone: Sequence[ProposalReferenceDto],
    clusters: Sequence[RelationClusterDto],
    measured: Sequence[Sequence[ProposalScoreDto]],
    ranking: RetrievalPolicy,
) -> dict[ProposalReferenceDto, tuple[ProposalReferenceDto, ...]]:
    """혼자인 명제마다 대표를 분류 선별과 같은 RRF 순위로 세웁니다. `measured` 는 `alone` 순서입니다."""
    items = ClusterItems(inputs)
    by_reference = {item.reference: item for item in inputs.current_items}
    pool = tuple(_as_live(by_reference[c.representative], items) for c in clusters)
    reference_of = {c.representative.id: c.representative for c in clusters}
    return {
        child: tuple(reference_of[p.id] for p in rank_proposals(pool, axes, ranking))
        for child, axes in zip(alone, measured, strict=True)
    }


def _as_live(item: MeetingProposalDto, items: ClusterItems) -> ProposalDto:
    """순위를 세우려 실시간 명제 모양으로 옮깁니다. 식별자 축은 마지막 인용 발화를 씁니다."""
    first = items.first_sequence(item.reference)
    last = max((items.sequence_of(c.segment_id) for c in item.citations), default=0)
    sequence = 0 if first == float("inf") else int(first)
    return ProposalDto(
        item.reference.id,
        item.reference.revision,
        item.kind,
        item.content,
        False,
        sequence,
        last,
    )

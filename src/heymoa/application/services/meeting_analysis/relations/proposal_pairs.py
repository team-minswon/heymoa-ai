"""안건을 다시 읽지 않고 같은 회의의 앞 명제를 쌍 판정 입력으로 묶습니다."""

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.meeting_links import LinkCandidateProposalDto
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import ProposalTimeline
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    candidate_sources,
    proposal_evidence,
)
from heymoa.application.services.meeting_analysis.relations.proposal_candidates import (
    accepts_relation_pair,
)
from heymoa.domain.value_objects.task import TaskStatus

__all__ = ["within_pair_batches"]


def within_pair_batches(
    inputs: MeetingInputDto, policy: MeetingLinksPolicy
) -> tuple[RelationPairsDto, ...]:
    timeline = ProposalTimeline.of(inputs)
    targets = tuple(
        item
        for item in timeline.ordered
        if item.kind in policy.past_kinds and item.task_status is not TaskStatus.COMPLETED
    )
    pairs: list[RelationPairDto] = []
    for source in candidate_sources(inputs, policy):
        earlier = [
            item
            for item in targets
            if timeline.last_key((item.reference,)) < timeline.last_key((source.reference,))
            and accepts_relation_pair(source.kind, item.kind)
        ]
        earlier.sort(key=lambda item: timeline.last_key((item.reference,)), reverse=True)
        earlier.sort(key=lambda item: -_surface(source.content, item.content))
        pairs.extend(
            _pair(inputs, source, target, policy) for target in earlier[: policy.within_candidates]
        )
    return tuple(
        RelationPairsDto(inputs.note_id, tuple(pairs[start : start + policy.pair_batch]))
        for start in range(0, len(pairs), policy.pair_batch)
    )


def _pair(
    inputs: MeetingInputDto,
    source: MeetingProposalDto,
    target: MeetingProposalDto,
    policy: MeetingLinksPolicy,
) -> RelationPairDto:
    return RelationPairDto(
        LinkCandidateProposalDto(
            source.reference,
            source.kind,
            source.content,
            proposal_evidence(inputs, source, policy),
            (),
        ),
        RelationTargetDto(
            inputs.note_id,
            target.reference,
            target.kind,
            target.content,
            proposal_evidence(inputs, target, policy),
        ),
    )


def _surface(left: str, right: str) -> float:
    a, b = _grams(left), _grams(right)
    return len(a & b) / len(a | b) if a or b else 0.0


def _grams(text: str) -> frozenset[str]:
    # T3는 낱말 패딩 없이 연속된 글자 세 개를 비교했습니다.
    folded = " ".join(text.lower().split())
    return frozenset(folded[index : index + 3] for index in range(max(len(folded) - 2, 0)))

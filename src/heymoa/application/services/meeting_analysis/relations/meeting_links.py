"""명제 관계의 후보 묶음과 검증 답을 연결합니다."""

import math
from collections.abc import Mapping, Sequence

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
)
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkCandidateProposalDto,
    LinkEvidenceDto,
    LinkHypothesisDraftDto,
    LinkHypothesisDto,
    LinkVerifyInputDto,
    MeetingLinkDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationTargetDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.proposal_candidates import (
    accepts_relation_pair,
    rank_prior_candidates,
)
from heymoa.application.services.meeting_analysis.relations.relation_links import link_from_answers
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "candidate_calls",
    "candidate_sources",
    "proposal_evidence",
    "hypotheses_from",
    "links_from",
    "past_items",
    "verify_batches",
    "approved_relation_targets",
    "approved_candidate_calls",
]


def past_items(
    notes: Sequence[PriorNoteDto], policy: MeetingLinksPolicy
) -> tuple[RelationTargetDto, ...]:
    """앞선 노트의 명제 가운데 도착점이 될 종류입니다. 근거는 앞 줄부터 정책 수만큼, 글자 상한으로 자릅니다."""
    items = []
    for note in notes:
        names = {s.id: s.name for s in note.speakers}
        for proposal in note.proposals:
            if (
                proposal.kind not in policy.past_kinds
                or proposal.task_status is TaskStatus.COMPLETED
            ):
                continue
            evidence = tuple(
                LinkEvidenceDto(
                    e.sequence,
                    names.get(e.speaker_id) if e.speaker_id else None,
                    e.text[: policy.evidence_chars],
                )
                for e in proposal.evidence[: policy.evidence_lines]
            )
            items.append(
                RelationTargetDto(
                    note.note_id,
                    proposal.reference,
                    proposal.kind,
                    proposal.content,
                    evidence,
                    note.started_at,
                )
            )
    return tuple(items)


def approved_relation_targets(
    items: Sequence[ApprovedItemDto], policy: MeetingLinksPolicy
) -> tuple[RelationTargetDto, ...]:
    """현재 승격 항목 가운데 완료된 할 일을 빼고 관계 비교 대상으로 옮깁니다."""
    return tuple(
        RelationTargetDto(None, item.reference, item.kind, item.content, ())
        for item in items
        if item.current
        and item.kind in policy.past_kinds
        and item.task_status is not TaskStatus.COMPLETED
    )


def candidate_calls(
    inputs: MeetingInputDto,
    past: Sequence[RelationTargetDto],
    policy: MeetingLinksPolicy,
    vectors: Mapping[str, tuple[float, ...]] | None = None,
) -> tuple[LinkCandidateInputDto, ...]:
    """앞선 명제의 RRF 후보를 고르고 후보가 있는 출발 명제를 호출 상한 안의 묶음으로 나눕니다."""
    ranked = [
        (proposal, rank_prior_candidates(proposal, past, vectors or {}, policy))
        for proposal in candidate_sources(inputs, policy)
    ]
    return _candidate_batches(inputs, ranked, policy)


def approved_candidate_calls(
    project: ProjectRelationInputDto, policy: MeetingLinksPolicy
) -> tuple[LinkCandidateInputDto, ...]:
    """승격 후보 조회가 고른 참조만 같은 후보→검증 경로로 옮깁니다."""
    targets = {item.reference: item for item in approved_relation_targets(project.targets, policy)}
    proposals = {item.reference: item for item in candidate_sources(project.meeting, policy)}
    ranked = [
        (
            proposal,
            tuple(
                targets[reference]
                for reference in source.candidates
                if reference in targets
                and accepts_relation_pair(proposal.kind, targets[reference].kind)
            ),
        )
        for source in project.sources
        if (proposal := proposals.get(source.proposal)) is not None
    ]
    return _candidate_batches(project.meeting, ranked, policy)


def _candidate_batches(
    inputs: MeetingInputDto,
    ranked: Sequence[tuple[MeetingProposalDto, tuple[RelationTargetDto, ...]]],
    policy: MeetingLinksPolicy,
) -> tuple[LinkCandidateInputDto, ...]:
    ranked = [(proposal, found) for proposal, found in ranked if found]
    if not ranked:
        return ()
    size = max(policy.min_candidate_chunk, math.ceil(len(ranked) / policy.max_candidate_calls))
    return tuple(
        _candidate_call(inputs, ranked[start : start + size], policy)
        for start in range(0, len(ranked), size)
    )


def candidate_sources(
    inputs: MeetingInputDto, policy: MeetingLinksPolicy
) -> tuple[MeetingProposalDto, ...]:
    return tuple(
        item
        for item in inputs.current_items
        if item.kind in policy.target_kinds and item.task_status is not TaskStatus.COMPLETED
    )


def hypotheses_from(
    call: LinkCandidateInputDto, drafts: Sequence[LinkHypothesisDraftDto]
) -> tuple[LinkHypothesisDto, ...]:
    """명제마다 첫 유효 후보 답을 받아 허용한 종류 짝의 강한 관계와 이어짐을 검증으로 보냅니다.

    그 명제에 보인 후보가 아닌 앞선 항목을 고른 답은 버립니다. 출력 스키마는 묶음 전체 번호를 받습니다.
    """
    seen: set[int] = set()
    found = []
    for draft in drafts:
        if draft.proposal in seen or not 0 <= draft.proposal < len(call.proposals):
            continue
        if draft.past is None:
            seen.add(draft.proposal)
            continue
        if draft.past not in call.proposals[draft.proposal].candidates:
            continue
        seen.add(draft.proposal)
        proposal, past = call.proposals[draft.proposal], call.past[draft.past]
        fate = draft.fate
        if (fate.is_strong() or fate is LinkFate.SUCCEEDS) and fate.accepts_pair(
            proposal.kind, past.kind
        ):
            found.append(LinkHypothesisDto(proposal, past, fate))
    return tuple(found)


def verify_batches(
    hypotheses: Sequence[LinkHypothesisDto], policy: MeetingLinksPolicy
) -> tuple[LinkVerifyInputDto, ...]:
    if not hypotheses:
        return ()
    size = max(policy.min_verify_batch, math.ceil(len(hypotheses) / policy.max_verify_calls))
    return tuple(
        LinkVerifyInputDto(tuple(hypotheses[start : start + size]))
        for start in range(0, len(hypotheses), size)
    )


def links_from(
    batch: LinkVerifyInputDto, answers: Sequence[LinkAnswerDraftDto]
) -> tuple[MeetingLinkDto, ...]:
    """가설의 관계 이름 대신 엄격한 조건표로 강한 관계와 이어짐을 복원합니다."""
    by_hypothesis: dict[int, LinkAnswerDraftDto] = {}
    for draft in answers:
        by_hypothesis.setdefault(draft.hypothesis, draft)
    links = []
    for index, hypothesis in enumerate(batch.hypotheses):
        answer = by_hypothesis.get(index)
        if answer is None:
            continue
        link = link_from_answers(_pair(hypothesis), answer)
        if link is not None:
            links.append(link)
    return tuple(links)


def _pair(hypothesis: LinkHypothesisDto) -> RelationPairDto:
    return RelationPairDto(hypothesis.proposal, hypothesis.past, hypothesis.fate)


def _candidate_call(
    inputs: MeetingInputDto,
    chunk: Sequence[tuple[MeetingProposalDto, tuple[RelationTargetDto, ...]]],
    policy: MeetingLinksPolicy,
) -> LinkCandidateInputDto:
    """묶음이 보는 앞선 항목만 처음 나온 순서로 모아 번호를 매깁니다."""
    pool: dict[int, RelationTargetDto] = {}
    for _, found in chunk:
        for item in found:
            pool.setdefault(id(item), item)
    position = {key: n for n, key in enumerate(pool)}
    proposals = tuple(
        LinkCandidateProposalDto(
            proposal.reference,
            proposal.kind,
            proposal.content,
            proposal_evidence(inputs, proposal, policy),
            tuple(position[id(item)] for item in found),
        )
        for proposal, found in chunk
    )
    return LinkCandidateInputDto(proposals, tuple(pool.values()))


def proposal_evidence(
    inputs: MeetingInputDto, proposal: MeetingProposalDto, policy: MeetingLinksPolicy
) -> tuple[LinkEvidenceDto, ...]:
    """이번 명제가 인용한 발화를 sequence 순으로 정책 수만큼 싣습니다. 화자는 이름을 알 때만 붙습니다."""
    names = {s.id: s.name for s in inputs.speakers}
    cited = {c.segment_id for c in proposal.citations}
    lines = sorted((u for u in inputs.utterances if u.id in cited), key=lambda u: u.sequence)
    return tuple(
        LinkEvidenceDto(
            u.sequence,
            names.get(u.speaker_id) if u.speaker_id else None,
            u.text[: policy.evidence_chars],
        )
        for u in lines[: policy.evidence_lines]
    )

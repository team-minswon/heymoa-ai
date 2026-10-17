"""명제 관계의 후보 묶음과 검증 답을 연결합니다."""

import math
from collections.abc import Sequence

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
    PastItemDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationTargetDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.relation_links import link_from_answers
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "candidate_calls",
    "hypotheses_from",
    "links_from",
    "past_items",
    "verify_batches",
    "approved_relation_targets",
]

_GRAM = 3
"""후보 순위는 글자 3-gram Jaccard 입니다. 실험 채택 구성의 검색과 같아야 측정이 유효합니다."""


def past_items(
    notes: Sequence[PriorNoteDto], policy: MeetingLinksPolicy
) -> tuple[PastItemDto, ...]:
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
                PastItemDto(
                    note.note_id,
                    note.started_at,
                    proposal.reference,
                    proposal.kind,
                    proposal.content,
                    evidence,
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
    inputs: MeetingInputDto, past: Sequence[PastItemDto], policy: MeetingLinksPolicy
) -> tuple[LinkCandidateInputDto, ...]:
    """이번 명제마다 표면이 겹치는 앞선 항목을 고르고, 후보가 있는 명제를 호출 상한 안의 묶음으로 나눕니다."""
    ranked = [
        (proposal, _rank(proposal.content, past, policy.candidates_per_proposal))
        for proposal in inputs.current_items
        if proposal.kind in policy.target_kinds and proposal.task_status is not TaskStatus.COMPLETED
    ]
    ranked = [(proposal, found) for proposal, found in ranked if found]
    if not ranked:
        return ()
    size = max(policy.min_candidate_chunk, math.ceil(len(ranked) / policy.max_candidate_calls))
    return tuple(
        _candidate_call(inputs, ranked[start : start + size], past, policy)
        for start in range(0, len(ranked), size)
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
    past = hypothesis.past
    return RelationPairDto(
        hypothesis.proposal,
        RelationTargetDto(
            past.note_id,
            past.reference,
            past.kind,
            past.content,
            past.evidence,
            past.started_at,
        ),
        hypothesis.fate,
    )


def _candidate_call(
    inputs: MeetingInputDto,
    chunk: Sequence[tuple[MeetingProposalDto, tuple[PastItemDto, ...]]],
    past: Sequence[PastItemDto],
    policy: MeetingLinksPolicy,
) -> LinkCandidateInputDto:
    """묶음이 보는 앞선 항목만 처음 나온 순서로 모아 번호를 매깁니다."""
    pool: dict[int, PastItemDto] = {}
    for _, found in chunk:
        for item in found:
            pool.setdefault(id(item), item)
    position = {key: n for n, key in enumerate(pool)}
    proposals = tuple(
        LinkCandidateProposalDto(
            proposal.reference,
            proposal.kind,
            proposal.content,
            _evidence(inputs, proposal, policy),
            tuple(position[id(item)] for item in found),
        )
        for proposal, found in chunk
    )
    return LinkCandidateInputDto(proposals, tuple(pool.values()))


def _evidence(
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


def _rank(content: str, pool: Sequence[PastItemDto], k: int) -> tuple[PastItemDto, ...]:
    """글자 3-gram Jaccard 로 겹치는 앞선 항목 상위 `k` 개입니다. 겹침이 0 이면 빼고, 같은 점수면 최근 회의가 앞입니다."""
    grams = _grams(content)
    scored = [(_jaccard(grams, _grams(item.content)), item) for item in pool]
    kept = [pair for pair in scored if pair[0] > 0]
    kept.sort(key=lambda pair: (pair[1].started_at, str(pair[1].reference.id)), reverse=True)
    kept.sort(key=lambda pair: -pair[0])
    return tuple(item for _, item in kept[:k])


def _grams(text: str) -> frozenset[str]:
    folded = " ".join(text.lower().split())
    return frozenset(folded[i : i + _GRAM] for i in range(max(len(folded) - _GRAM + 1, 0)))


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0

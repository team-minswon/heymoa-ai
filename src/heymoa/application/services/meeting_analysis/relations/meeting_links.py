"""회의 간 연결 판정의 순서와 정책입니다. 모델 호출은 그래프가 하고, 여기서는 무엇을 부를지와 답을 어떻게 거를지만 정합니다.

후보 단계가 이번 명제마다 앞선 항목과의 관계 가설을 세우고, 화면에 내지 않는 관계(이어짐·재언급·새 항목)는 그 자리에서
버립니다. 검증 단계가 남은 가설의 조건에 답하면 조건이 모두 「예」인 것만 연결이 됩니다(`LinkFate.blocked_by`).
"""

import math
from collections.abc import Mapping, Sequence

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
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
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import ProposalTimeline
from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "candidate_calls",
    "hypotheses_from",
    "links_from",
    "past_items",
    "verify_batches",
    "pair_links_from",
    "latest_same_meeting_links",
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
            if proposal.kind not in policy.past_kinds:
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
        if proposal.kind in policy.target_kinds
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
    """후보 단계 답을 가설로 옮깁니다. 명제마다 첫 답 하나만 받고, 화면에 내지 않는 관계는 검증 전에 버립니다.

    그 명제에 보인 후보가 아닌 앞선 항목을 고른 답은 버립니다. 출력 스키마는 묶음 전체 번호를 받습니다.
    """
    seen: set[int] = set()
    found = []
    for draft in drafts:
        if draft.past is None or draft.proposal in seen:
            continue
        if draft.past not in call.proposals[draft.proposal].candidates:
            continue
        seen.add(draft.proposal)
        proposal, past = call.proposals[draft.proposal], call.past[draft.past]
        fate = draft.fate.on_target(past.kind)
        if fate.is_shown():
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
    """조건이 모두 「예」인 가설만 연결로 냅니다. 답이 빠진 가설은 「모름」으로 보고 버립니다."""
    by_hypothesis: Mapping[int, LinkAnswerDraftDto] = {a.hypothesis: a for a in answers}
    links = []
    for index, hypothesis in enumerate(batch.hypotheses):
        answer = by_hypothesis.get(index)
        if answer is None or hypothesis.fate.blocked_by(answer.answers):
            continue
        links.append(
            MeetingLinkDto(
                hypothesis.proposal.reference,
                hypothesis.past.note_id,
                hypothesis.past.reference,
                hypothesis.fate,
                tuple(e.sequence for e in hypothesis.proposal.evidence),
                answer.reason,
            )
        )
    return tuple(links)


def pair_links_from(
    batch: RelationPairsDto, answers: Sequence[LinkAnswerDraftDto]
) -> tuple[MeetingLinkDto, ...]:
    """새 쌍 판정의 조건표를 적용하며 같은 쌍의 답은 첫 번째만 읽습니다."""
    seen: set[int] = set()
    links = []
    for answer in answers:
        index = answer.hypothesis
        if index in seen or not 0 <= index < len(batch.pairs):
            continue
        seen.add(index)
        pair = batch.pairs[index]
        if not answer.reason.strip():
            continue
        if (
            pair.target.note_id == batch.note_id
            and pair.source.reference.id == pair.target.reference.id
        ):
            continue
        fate = LinkFate.from_answers(pair.source.kind, pair.target.kind, answer.answers)
        if fate is not None:
            links.append(_pair_link(pair, fate, answer.reason))
    return tuple(links)


def _pair_link(pair: RelationPairDto, fate: LinkFate, reason: str) -> MeetingLinkDto:
    return MeetingLinkDto(
        pair.source.reference,
        pair.target.note_id,
        pair.target.reference,
        fate,
        tuple(line.sequence for line in pair.source.evidence),
        reason,
    )


def latest_same_meeting_links(
    inputs: MeetingInputDto, links: Sequence[MeetingLinkDto]
) -> tuple[MeetingLinkDto, ...]:
    """뒤 명제마다 유효한 앞 명제 가운데 마지막에 다룬 하나만 남깁니다."""
    timeline = ProposalTimeline.of(inputs)
    best: dict[ProposalReferenceDto, tuple[tuple[float, float, Tsid], MeetingLinkDto]] = {}
    for link in links:
        target = link.target
        if link.target_note_id != inputs.note_id or not isinstance(target, ProposalReferenceDto):
            continue
        if link.source not in timeline.spans or target not in timeline.spans:
            continue
        moment = timeline.last_key((target,))
        if moment >= timeline.last_key((link.source,)):
            continue
        kept = best.get(link.source)
        if kept is None or moment > kept[0]:
            best[link.source] = moment, link
    return tuple(best[item.reference][1] for item in timeline.ordered if item.reference in best)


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

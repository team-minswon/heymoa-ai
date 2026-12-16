"""관계의 조건 답을 참조로 복원하고 같은 회의의 앞 명제를 줄입니다."""

from collections.abc import Sequence

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import LinkAnswerDraftDto, MeetingLinkDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairDto, RelationPairsDto
from heymoa.application.dto.meeting_analysis.settled_agendas import ProposalTimeline
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.relations.meeting_link import LinkFate

__all__ = ["pair_links_from", "link_from_answers", "latest_same_meeting_links"]


def pair_links_from(
    batch: RelationPairsDto, answers: Sequence[LinkAnswerDraftDto]
) -> tuple[MeetingLinkDto, ...]:
    """새 쌍 판정에 조건표를 적용합니다. 같은 쌍의 답은 첫 번째만 읽습니다."""
    seen: set[int] = set()
    links = []
    for answer in answers:
        index = answer.hypothesis
        if index in seen or not 0 <= index < len(batch.pairs):
            continue
        seen.add(index)
        pair = batch.pairs[index]
        if (
            pair.target.note_id == batch.note_id
            and pair.source.reference.id == pair.target.reference.id
        ):
            continue
        link = link_from_answers(pair, answer)
        if link is not None:
            links.append(link)
    return tuple(links)


def link_from_answers(pair: RelationPairDto, answer: LinkAnswerDraftDto) -> MeetingLinkDto | None:
    fate = LinkFate.from_answers(pair.source.kind, pair.target.kind, answer.answers)
    if fate is None or not answer.reason.strip():
        return None
    return MeetingLinkDto(
        pair.source.reference,
        pair.target.note_id,
        pair.target.reference,
        fate,
        tuple(line.sequence for line in pair.source.evidence),
        answer.reason,
    )


def latest_same_meeting_links(
    inputs: MeetingInputDto, links: Sequence[MeetingLinkDto]
) -> tuple[MeetingLinkDto, ...]:
    """뒤 명제마다 강한 관계를 앞세우고, 같은 강도면 마지막에 다룬 하나를 남깁니다."""
    timeline = ProposalTimeline.of(inputs)
    best: dict[ProposalReferenceDto, tuple[tuple[bool, float, float, Tsid], MeetingLinkDto]] = {}
    for link in links:
        target = link.target
        if link.target_note_id != inputs.note_id or not isinstance(target, ProposalReferenceDto):
            continue
        if link.source not in timeline.spans or target not in timeline.spans:
            continue
        moment = timeline.last_key((target,))
        if moment >= timeline.last_key((link.source,)):
            continue
        rank = (link.fate.is_strong(), *moment)
        kept = best.get(link.source)
        if kept is None or rank > kept[0]:
            best[link.source] = rank, link
    return tuple(best[item.reference][1] for item in timeline.ordered if item.reference in best)

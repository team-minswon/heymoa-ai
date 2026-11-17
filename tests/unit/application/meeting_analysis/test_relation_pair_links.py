from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkAnswerDraftDto,
    LinkCandidateProposalDto,
    LinkEvidenceDto,
    MeetingLinkDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.relation_links import (
    latest_same_meeting_links,
    pair_links_from,
)
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate

SOURCE = LinkCandidateProposalDto(
    ProposalReferenceDto(Tsid(1), 2),
    ProposalKind.DECISION,
    "현재 결정",
    (LinkEvidenceDto(3, None, "근거"),),
    (),
)
TARGET = RelationTargetDto(
    Tsid(9),
    ProposalReferenceDto(Tsid(2), 3),
    ProposalKind.ISSUE,
    "이전 이슈",
    (),
)
BATCH = RelationPairsDto(Tsid(10), (RelationPairDto(SOURCE, TARGET),))
PARTIAL = LinkAnswerDraftDto(
    0,
    {
        LinkCondition.SAME_TARGET: LinkAnswer.YES,
        LinkCondition.CONTINUES: LinkAnswer.YES,
        LinkCondition.TEAM_DECIDED: LinkAnswer.YES,
        LinkCondition.CLOSED: LinkAnswer.NO,
    },
    "일부를 다뤘습니다.",
)


def test_약한_이어짐도_명제와_근거_참조를_보존해_냅니다() -> None:
    links = pair_links_from(BATCH, (PARTIAL,))

    assert [
        (link.source, link.target_note_id, link.target, link.fate, link.evidence_sequences)
        for link in links
    ] == [(SOURCE.reference, Tsid(9), TARGET.reference, LinkFate.SUCCEEDS, (3,))]


def test_승격_항목의_전체_해결은_승격_참조로_냅니다() -> None:
    target = replace(TARGET, note_id=None, reference=ApprovedReferenceDto(Tsid(2), 4))
    answer = replace(PARTIAL, answers={**PARTIAL.answers, LinkCondition.CLOSED: LinkAnswer.YES})
    batch = replace(BATCH, pairs=(RelationPairDto(SOURCE, target),))
    (link,) = pair_links_from(batch, (answer,))

    assert (link.target_note_id, link.target, link.fate) == (
        None,
        target.reference,
        LinkFate.RESOLVES,
    )


@pytest.mark.parametrize("index", [-1, 1, 99])
def test_범위_밖_쌍의_답은_버립니다(index: int) -> None:
    assert pair_links_from(BATCH, (replace(PARTIAL, hypothesis=index),)) == ()


def test_중복_답으로_처음의_무관_판정을_뒤집지_않습니다() -> None:
    assert pair_links_from(BATCH, (replace(PARTIAL, answers={}), PARTIAL)) == ()


def test_근거_설명이_빈_답은_그_쌍만_버립니다() -> None:
    assert pair_links_from(BATCH, (replace(PARTIAL, reason="  "),)) == ()


def test_같은_회의의_자기_연결은_revision이_달라도_버립니다() -> None:
    target = replace(TARGET, note_id=BATCH.note_id, reference=replace(SOURCE.reference, revision=1))
    assert (
        pair_links_from(replace(BATCH, pairs=(RelationPairDto(SOURCE, target),)), (PARTIAL,)) == ()
    )


def ordered(meeting: MeetingInputDto) -> MeetingInputDto:
    proposals = tuple(
        replace(
            item, citations=(OriginalCitationDto(line.id, CitationRole.SUPPORTS),), resolves=None
        )
        for item, line in zip(meeting.current_items[:3], meeting.utterances[:3], strict=True)
    )
    return replace(meeting, proposals=tuple(reversed(proposals)))


@pytest.mark.parametrize("reverse", [False, True])
def test_답의_완료_순서와_관계없이_가장_최근의_앞_명제를_남깁니다(
    meeting: MeetingInputDto,
    reverse: bool,
) -> None:
    inputs = ordered(meeting)
    last, recent, old = inputs.proposals
    links = tuple(
        MeetingLinkDto(
            last.reference,
            inputs.note_id,
            target.reference,
            LinkFate.SUCCEEDS,
            (3,),
            "이어집니다.",
        )
        for target in (old, recent)
    )
    result = latest_same_meeting_links(inputs, tuple(reversed(links)) if reverse else links)

    assert [link.target for link in result] == [recent.reference]


def test_자기_뒤_명제와_입력에_없는_revision은_앞_명제로_고르지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    inputs = ordered(meeting)
    last, recent, _ = inputs.proposals
    links = tuple(
        MeetingLinkDto(
            recent.reference,
            inputs.note_id,
            target,
            LinkFate.SUCCEEDS,
            (2,),
            "이어집니다.",
        )
        for target in (last.reference, recent.reference, replace(last.reference, revision=99))
    )

    assert latest_same_meeting_links(inputs, links) == ()


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("old_fate", "recent_fate", "choose_old"),
    [
        (LinkFate.CANCELS, LinkFate.SUCCEEDS, True),
        (LinkFate.SUCCEEDS, LinkFate.CONFLICTS_WITH, False),
        (LinkFate.CANCELS, LinkFate.CONFLICTS_WITH, False),
    ],
)
def test_강한_관계를_우선하고_같은_강도에서는_최근_하나만_남깁니다(
    meeting: MeetingInputDto,
    reverse: bool,
    old_fate: LinkFate,
    recent_fate: LinkFate,
    choose_old: bool,
) -> None:
    inputs = ordered(meeting)
    last, recent, old = inputs.proposals
    links = tuple(
        MeetingLinkDto(last.reference, inputs.note_id, target.reference, fate, (3,), "근거입니다.")
        for target, fate in zip((old, recent), (old_fate, recent_fate), strict=True)
    )
    found = latest_same_meeting_links(inputs, tuple(reversed(links)) if reverse else links)

    assert [(link.target, link.fate) for link in found] == [
        (old.reference, old_fate) if choose_old else (recent.reference, recent_fate)
    ]

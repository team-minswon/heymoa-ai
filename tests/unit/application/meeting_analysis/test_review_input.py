from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.review import (
    ReviewItem,
    ReviewReference,
    ReviewSnapshot,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.meeting_archive import input_version


def _item(meeting: MeetingInput) -> ReviewItem:
    source = meeting.proposals[0]
    return ReviewItem(
        ReviewReference(source.reference.id, 1),
        source.kind,
        "사람이 수정한 내용",
        True,
        source.citations,
        source.reference,
    )


def test_같은_ID의_검토항목과_원본은_다른_참조입니다(meeting: MeetingInput) -> None:
    item = _item(meeting)
    assert len({item.reference, item.original}) == 2


@pytest.mark.parametrize("original", [None, ProposalReference(Tsid(1), 99)])
def test_사람_추가는_원본을_만들지_않고_잘못된_출처는_거절합니다(
    meeting: MeetingInput, original: ProposalReference | None
) -> None:
    review = ReviewSnapshot(Tsid(900), 1, (replace(_item(meeting), original=original),))
    if original is None:
        assert replace(meeting, review=review).proposals == meeting.proposals
    else:
        with pytest.raises(ValueError, match="원본 참조·revision"):
            replace(meeting, review=review)


def test_검토본_변경은_원본이_같아도_새_입력입니다(meeting: MeetingInput) -> None:
    review = ReviewSnapshot(Tsid(900), 1, (_item(meeting),))
    before = replace(meeting, review=review)
    after = replace(meeting, review=replace(review, revision=2, items=()))
    assert len({input_version(meeting), input_version(before), input_version(after)}) == 3


def test_검토_항목의_중복_ID는_revision이_달라도_거절합니다(meeting: MeetingInput) -> None:
    item = _item(meeting)
    with pytest.raises(ValueError, match="ID가 중복"):
        ReviewSnapshot(
            Tsid(900), 1, (item, replace(item, reference=replace(item.reference, revision=2)))
        )


def test_검토_항목의_외부_전사_근거를_버리지_않습니다(meeting: MeetingInput) -> None:
    item = _item(meeting)
    external = replace(item.citations[0], segment_id=Tsid(999))
    review = ReviewSnapshot(Tsid(900), 1, (replace(item, citations=(external,)),))
    with pytest.raises(ValueError, match="전사 근거"):
        replace(meeting, review=review)

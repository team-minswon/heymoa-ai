import json
from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import ContextDraft, RelationDrafts
from heymoa.application.dto.meeting_analysis.review import (
    ReviewItem,
    ReviewReference,
    ReviewSnapshot,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import label_of, resolve_label, screen_relations
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.rendering.meeting import render_meeting


@pytest.fixture
def reviewed(meeting: MeetingInput) -> MeetingInput:
    source = meeting.proposals[0]
    included = ReviewItem(
        ReviewReference(source.reference.id, 2),
        source.kind,
        "편집 후 내용",
        True,
        source.citations,
        source.reference,
    )
    excluded = replace(included, reference=ReviewReference(Tsid(910), 1), included=False)
    added = replace(included, reference=ReviewReference(Tsid(911), 1), original=None)
    return replace(meeting, review=ReviewSnapshot(Tsid(900), 3, (excluded, included, added)))


def test_모델은_제외되지_않은_검토본을_읽고_그_참조로_복원됩니다(reviewed: MeetingInput) -> None:
    body = json.loads(render_meeting(reviewed))
    restored = tuple(
        resolve_label(reviewed, item["label"])
        for group in body["proposals"].values()
        for item in group
    )
    assert restored == tuple(item.reference for item in reviewed.analysis_items)


def test_편집_전_원본은_출처로만_남고_사람_추가에는_원본이_없습니다(reviewed: MeetingInput) -> None:
    items = [
        item
        for group in json.loads(render_meeting(reviewed))["proposals"].values()
        for item in group
    ]
    assert [(item["content"], item["original_source_only"]) for item in items] == [
        (
            "편집 후 내용",
            {
                "kind": reviewed.proposals[0].kind,
                "content": reviewed.proposals[0].content,
                "revision": reviewed.proposals[0].reference.revision,
                "status": reviewed.proposals[0].status,
                "close_reason": reviewed.proposals[0].close_reason,
            },
        ),
        ("편집 후 내용", None),
    ]


def test_검토본에서는_포함된_검토_항목만_라벨을_받습니다(reviewed: MeetingInput) -> None:
    """원본·제외 항목·옛 revision 은 표에 없으므로 모델이 가리킬 라벨 자체가 없습니다. 표에 있는
    라벨은 검토 항목의 현재 참조로만 해석됩니다."""
    labels = [label_of(reviewed, item.reference) for item in reviewed.analysis_items]
    resolved = [resolve_label(reviewed, label) for label in labels]
    assert (resolved, all(isinstance(ref, ReviewReference) for ref in resolved), len(labels)) == (
        [item.reference for item in reviewed.analysis_items],
        True,
        2,
    )


def test_표_밖_라벨의_맥락_설명은_그것만_빠집니다(reviewed: MeetingInput) -> None:
    drafts = RelationDrafts((ContextDraft("D9", "설명", (), RelationJudgment.UNCERTAIN),), ())
    screening = screen_relations(reviewed, drafts)
    assert (screening.result.contexts, len(screening.dropped)) == ((), 1)

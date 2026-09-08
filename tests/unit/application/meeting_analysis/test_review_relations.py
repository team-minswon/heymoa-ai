import json
from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import ContextAddition, RelationResult
from heymoa.application.dto.meeting_analysis.review import (
    AnalysisReference,
    ReviewItem,
    ReviewReference,
    ReviewSnapshot,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import resolve_proposal, validate_relations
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
        resolve_proposal(reviewed, item["number"], item["revision"]) for item in body["proposals"]
    )
    assert restored == tuple(item.reference for item in reviewed.analysis_items)


def test_편집_전_원본은_출처로만_남고_사람_추가에는_원본이_없습니다(reviewed: MeetingInput) -> None:
    items = json.loads(render_meeting(reviewed))["proposals"]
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


@pytest.mark.parametrize("target", ["original", "excluded", "stale"])
def test_원본이나_제외된_항목과_오래된_revision은_현재_결과가_아닙니다(
    reviewed: MeetingInput, target: str
) -> None:
    references: dict[str, AnalysisReference] = {
        "original": reviewed.proposals[0].reference,
        "excluded": ReviewReference(Tsid(910), 1),
        "stale": ReviewReference(reviewed.proposals[0].reference.id, 1),
    }
    result = RelationResult(
        (ContextAddition(references[target], "설명", (), RelationJudgment.UNCERTAIN),), ()
    )
    with pytest.raises(ValueError, match="참조·revision"):
        validate_relations(reviewed, result)

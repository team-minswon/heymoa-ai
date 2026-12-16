from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import PriorNoteDto, PriorProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    candidate_calls,
    past_items,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().meeting_analysis.meeting_links


@pytest.mark.parametrize("status", [None, *TaskStatus])
@pytest.mark.parametrize("scope", ["current", "prior"])
def test_명시적인_완료_업무만_관계_양쪽_후보에서_제외합니다(
    meeting: MeetingInputDto, status: TaskStatus | None, scope: str
) -> None:
    task = next(p for p in meeting.current_items if p.kind is ProposalKind.ACTION_ITEM)
    current = replace(task, task_status=status if scope == "current" else None)
    prior = PriorProposalDto(
        replace(task.reference, id=Tsid(900)),
        task.kind,
        task.content,
        task.status,
        (),
        status if scope == "prior" else None,
    )
    note = PriorNoteDto(Tsid(90), datetime(2026, 10, 1, tzinfo=UTC), (), (), (prior,))
    inputs = replace(meeting, proposals=(current,), prior_notes=(note,))
    calls = candidate_calls(inputs, past_items(inputs.prior_notes, POLICY), POLICY)

    assert bool(calls) is (status is not TaskStatus.COMPLETED)

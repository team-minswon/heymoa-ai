"""담당·기한 판정에 모델이 받는 것입니다. 할 일마다 인용 발화와 앞뒤 창을 가리키고, 창 안의 발화만 싣습니다.

할 일 번호는 관계 생성과 같은 할 일 표(`T1`…)의 숫자이고, 발화·화자 번호는 회의 전체의 번호입니다.
"""

import json
from typing import Any

from heymoa.application.dto.meeting_analysis.assignment import AssignmentInputDto
from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto, ProposalReferenceDto
from heymoa.application.services.meeting_analysis.references import proposal_tables
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.rendering.meeting_transcript import (
    render_participants,
    render_speakers,
    render_utterances,
)

__all__ = ["render_assignment_input"]


def render_assignment_input(inputs: AssignmentInputDto) -> str:
    return json.dumps(_assignment_content(inputs), ensure_ascii=False, separators=(",", ":"))


def _assignment_content(inputs: AssignmentInputDto) -> dict[str, Any]:
    meeting = inputs.meeting
    actions = proposal_tables(meeting)[ProposalKind.ACTION_ITEM]
    items: dict[ProposalReferenceDto, MeetingProposalDto] = {
        item.reference: item for item in meeting.proposals
    }
    utterances = meeting.utterance_numbers()
    shown = {utterance for window in inputs.windows for utterance in window.utterances}
    return {
        "analysis_date": meeting.analysis_date.isoformat(),
        "action_items": [
            {
                "number": actions.number_of(window.proposal),
                "content": items[window.proposal].content,
                "citations": [
                    utterances.number_of(citation.segment_id)
                    for citation in items[window.proposal].citations
                ],
                "window": [utterances.number_of(utterance) for utterance in window.utterances],
            }
            for window in inputs.windows
        ],
        "utterances": render_utterances(meeting, shown),
        "speakers": render_speakers(meeting),
        "participants": render_participants(meeting),
    }

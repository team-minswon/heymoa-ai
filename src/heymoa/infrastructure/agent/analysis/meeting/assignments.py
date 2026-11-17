"""회의 항목의 담당자 · 기한 배정을 모델에 묻습니다."""

from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.agent.analysis.meeting.call import MeetingModelCall
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.rendering.meeting_assignments import render_assignment_input

__all__ = ["LangChainAssignments"]


class LangChainAssignments:
    def __init__(self, call: MeetingModelCall, spec: MeetingCall) -> None:
        self._call = call
        self._spec = spec

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        return await self._call.generate(
            render_assignment_input(inputs),
            self._spec,
            AssignmentOutput,
            AnalysisRegion.ITEM_ENRICHMENT,
            run_id,
            "assignments",
            lambda output: output.to_drafts(),
        )

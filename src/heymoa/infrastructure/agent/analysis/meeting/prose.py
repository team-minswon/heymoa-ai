"""안건마다의 글과 회의 개요를 모델에게 쓰게 합니다."""

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.agent.analysis.meeting.call import MeetingModelCall
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.rendering.meeting_summary import (
    SummaryPhrases,
    render_agenda_prose,
    render_meeting_overview,
)

__all__ = ["LangChainAgendaProse"]


class LangChainAgendaProse:
    def __init__(
        self,
        call: MeetingModelCall,
        *,
        prose: MeetingCall,
        overview: MeetingCall,
        summary: SummaryPhrases,
    ) -> None:
        self._call = call
        self._prose = prose
        self._overview = overview
        self._summary = summary

    async def read_prose(self, inputs: AgendaReadingInputDto, run_id: Tsid) -> AgendaProseDraftDto:
        return await self._call.generate(
            render_agenda_prose(inputs, self._summary),
            self._prose,
            prose_output(len(inputs.proposals)),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_prose",
            lambda output: output.to_draft(self._summary.language),
        )

    async def write_overview(
        self, inputs: MeetingOverviewInputDto, run_id: Tsid
    ) -> MeetingOverviewDraftDto:
        return await self._call.generate(
            render_meeting_overview(inputs, self._summary),
            self._overview,
            MeetingOverviewOutput,
            AnalysisRegion.SUMMARY,
            run_id,
            "overview",
            lambda output: output.to_draft(self._summary.language),
        )

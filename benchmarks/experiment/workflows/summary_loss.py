"""실시간 명제를 누적한 뒤 운영 회의 요약 경로까지 잇는 workflow입니다."""

from collections.abc import AsyncGenerator

from benchmarks.assembly import subjects
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.live import classify_session
from benchmarks.experiment.workflows.meeting import agenda_value, region_row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.live.ledger import ProposalLedger
from benchmarks.meeting.cases import MeetingCase, meeting_input_from_session
from benchmarks.meeting.run import analyze_meeting
from benchmarks.server.responses import note_id_of
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.infrastructure.llm.prompts import StaticPrompts


class SummaryLossAdapter:
    """배치별 누적 원장을 회의 입력으로 옮겨 관계와 요약을 생성합니다."""

    async def rows(self, cases: CaseSet[TranscriptSession], run: RunContext) -> AsyncGenerator[Row]:
        sessions = tuple(session for _, session in cases.cases)
        ledger = ProposalLedger()
        fed = ledger.open_proposals if run.settings.live.feed_proposals else None
        prompts = StaticPrompts(run.policies.prompt_fallbacks)
        async with subjects(
            sessions, models=run.models, policies=run.policies, proposals=fed
        ) as built:
            for session_id, session in cases.cases:
                base: Row = {
                    "condition": run.condition,
                    "case_id": session_id,
                    "workflow": Workflow.SUMMARY_LOSS.value,
                }
                live = await classify_session(built, ledger, session, run)
                if not live["ok"]:
                    yield base | live
                    continue
                try:
                    note_id = note_id_of(session)
                    proposals = tuple(
                        head.to_meeting_proposal() for head in ledger.proposals(note_id)
                    )
                    case = MeetingCase(meeting_input_from_session(session, proposals), None)
                    agendas: list[AgendaSummaryDto] = []
                    outcomes = await analyze_meeting(
                        case,
                        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}),
                        policies=run.policies,
                        models=run.models,
                        prompts=prompts,
                        meeting=run.settings.meeting,
                        report=lambda _run_id, summary: agendas.append(summary),  # noqa: B023 — 같은 회의 안에서만 불립니다.
                    )
                except Exception as error:  # noqa: BLE001 — 한 회의의 실패를 다음 회의와 격리합니다.
                    yield (
                        base
                        | live
                        | {
                            "ok": False,
                            "error": f"{type(error).__name__}: {error}",
                        }
                    )
                    continue
                row = base | live | region_row(outcomes)
                yield row | {"agenda": agenda_value(agendas[-1])} if agendas else row

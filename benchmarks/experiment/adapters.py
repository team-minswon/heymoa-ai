"""workflow별 케이스 로더와 실행기 등록부입니다."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.workflows.chat import ChatAdapter, load_chat_cases
from benchmarks.experiment.workflows.live import (
    LiveAdapter,
    load_selected_transcript_sessions,
    load_transcript_sessions,
)
from benchmarks.experiment.workflows.meeting import MeetingAdapter, load_meeting_cases
from benchmarks.experiment.workflows.port import CaseSet, WorkflowAdapter
from benchmarks.experiment.workflows.project import (
    ProjectRelationAdapter,
    ProjectSummaryAdapter,
    load_relation_case_set,
    load_summary_case_set,
)
from benchmarks.experiment.workflows.summary_loss import SummaryLossAdapter
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

CASE_LOADERS: dict[Workflow, Callable[[str, Path], CaseSet[Any]]] = {
    Workflow.ANALYSIS: load_transcript_sessions,
    Workflow.CHAT: load_chat_cases,
    Workflow.LIVE: load_transcript_sessions,
    Workflow.MEETING_RELATION: load_meeting_cases,
    Workflow.MEETING_EVALUATION: load_meeting_cases,
    Workflow.MEETING_SUMMARY: load_meeting_cases,
    Workflow.SUMMARY_LOSS: load_transcript_sessions,
    Workflow.PROJECT_RELATION: load_relation_case_set,
    Workflow.PROJECT_SUMMARY: load_summary_case_set,
}

CASE_SELECTORS: dict[
    Workflow,
    Callable[[str, Path, tuple[str, ...], Mapping[str, str] | None], CaseSet[Any]],
] = {Workflow.LIVE: load_selected_transcript_sessions}
"""채점이 앞서 실행된 기록도 읽을 수 있도록 모든 workflow를 등록합니다."""

ADAPTERS: dict[Workflow, WorkflowAdapter[Any]] = {
    Workflow.CHAT: ChatAdapter(),
    Workflow.LIVE: LiveAdapter(),
    Workflow.MEETING_RELATION: MeetingAdapter(
        Workflow.MEETING_RELATION, frozenset({AnalysisRegion.RELATIONS})
    ),
    Workflow.MEETING_EVALUATION: MeetingAdapter(
        Workflow.MEETING_EVALUATION, frozenset({AnalysisRegion.EVALUATION})
    ),
    Workflow.MEETING_SUMMARY: MeetingAdapter(
        Workflow.MEETING_SUMMARY, frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY})
    ),
    Workflow.SUMMARY_LOSS: SummaryLossAdapter(),
    Workflow.PROJECT_RELATION: ProjectRelationAdapter(),
    Workflow.PROJECT_SUMMARY: ProjectSummaryAdapter(),
}
"""운영 호출 경계가 없는 ANALYSIS를 제외한 실행 가능한 workflow입니다."""


def register_candidate_case_selector(
    workflow: Workflow,
    selector: Callable[[str, Path, tuple[str, ...], Mapping[str, str] | None], CaseSet[Any]],
) -> None:
    """Candidate phase만 읽는 selector를 한 번 등록합니다."""
    if workflow in CASE_SELECTORS:
        raise ValueError(f"candidate case selector가 이미 등록됐습니다: {workflow.value}")
    CASE_SELECTORS[workflow] = selector

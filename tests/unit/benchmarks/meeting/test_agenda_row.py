"""회의 뒤 분석 자리의 기록 줄은 안건 요약의 대체 사유를 싣습니다. 대체도 영역으로는 성공이라 여기서만 보입니다."""

from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.workflows.meeting import MeetingAdapter
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.settings import DEFAULT_SETTINGS, MeetingSettings, load_settings
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.meeting.gateway import MeetingGateway
from tests.unit.benchmarks.meeting.test_run import CASE, _models

SETTINGS = load_settings(DEFAULT_SETTINGS)


async def test_안건_요약을_켜면_기록에_단계별_대체_사유가_실린다() -> None:
    settings = SETTINGS.model_copy(
        update={"meeting": MeetingSettings(agenda_summary=True, summary_relations=False)}
    )
    run = RunContext("e", "c", load_policies(), _models(MeetingGateway()), settings)
    adapter = MeetingAdapter(
        Workflow.MEETING_SUMMARY, frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY})
    )

    rows = [row async for row in adapter.rows(CaseSet("samples", (("c1", CASE),)), run)]

    assert set(rows[0]["agenda"]) == {
        "segmentation",
        "readings",
        "synthesis",
        "split_conclusions",
        "reconciliations",
        "changed_conclusions",
        "dropped",
    }

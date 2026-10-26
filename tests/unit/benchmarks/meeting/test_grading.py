"""채점과 보고서가 회의 뒤 분석 자리를 아는지 봅니다. 모르면 그 자리 실험의 채점·보고서가 멈춥니다."""

import pytest

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import load_rubric
from benchmarks.grading.seats import RUBRIC_OF, subjects_of
from benchmarks.report.measures.latency import latency_measure as _latency
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.domain.value_objects.language import Language

MEETING = (Workflow.MEETING_SUMMARY,)


@pytest.mark.parametrize("workflow", MEETING, ids=str)
def test_회의_자리의_루브릭은_실행하는_자리다(workflow: Workflow) -> None:
    assert load_rubric(RUBRIC_OF[workflow]).executed


@pytest.mark.parametrize("workflow", MEETING, ids=str)
def test_회의_자리의_루브릭은_같은_자리를_가리킨다(workflow: Workflow) -> None:
    assert load_rubric(RUBRIC_OF[workflow]).workflow == workflow.value


@pytest.mark.parametrize("workflow", MEETING, ids=str)
def test_회의_자리는_판정_단위를_푸는_법을_갖는다(workflow: Workflow) -> None:
    assert callable(
        subjects_of(workflow, load_settings(DEFAULT_SETTINGS).grading, load_judge_text(Language.KO))
    )


@pytest.mark.parametrize("workflow", MEETING, ids=str)
def test_보고서가_회의_자리의_지연_행을_세운다(workflow: Workflow) -> None:
    assert _latency(workflow, "replay").value is None

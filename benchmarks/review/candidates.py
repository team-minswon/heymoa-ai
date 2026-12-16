"""앵커 후보를 고르고 두 계열 주석 모델에게 따로 받습니다.

spec 은 후보를 고르는 규칙을 정하지 않아 설정한 수만큼 앞에서부터 고릅니다. 조건·케이스 순이고 한 케이스 안에서는
기록 순서입니다(단위 id 의 번호 순). 판정자 등급으로 고르지 않습니다 — 고르는 데 판정자가 끼면 앵커가 판정자에게
유리한 단위로 기웁니다.
"""

from collections.abc import Callable

from benchmarks.budget.meter import Meter
from benchmarks.cassette.transport import Gateway
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import load_rubric, load_scale
from benchmarks.grading.run import Graded
from benchmarks.review.annotation import (
    AnchorAnnotation,
    AnnotationInput,
    annotate_anchor,
    load_annotation_prompt,
)
from benchmarks.review.annotators import open_annotators
from benchmarks.review.inputs import (
    analysis_annotation_inputs,
    chat_annotation_inputs,
    live_annotation_inputs,
)
from benchmarks.settings import AnnotationSettings

__all__ = ["annotate_candidates", "select_anchor_candidates"]

_InputsOf = Callable[[Graded, Row], tuple[AnnotationInput, ...]]


def select_anchor_candidates(graded: Graded, count: int) -> tuple[AnnotationInput, ...]:
    """성공한 기록의 판정 단위를 조건·케이스 순으로 늘어놓고 앞에서 `count` 개를 고릅니다."""
    inputs_of = _INPUTS_OF.get(graded.experiment.workflow, _subject_inputs)
    units = [unit for row in graded.ok_rows() for unit in inputs_of(graded, row)]
    units.sort(key=lambda unit: (unit.condition, unit.case_id))
    return tuple(units[:count])


async def annotate_candidates(
    graded: Graded, settings: AnnotationSettings, *, meter: Meter, gateway: Gateway
) -> tuple[AnchorAnnotation, ...]:
    """후보마다 두 모델의 주석을 받습니다. 상한에 걸리면 남은 후보는 부르지 않습니다."""
    prompt = load_annotation_prompt(load_rubric(graded.rubric), load_scale())
    candidates = select_anchor_candidates(graded, settings.candidates)
    annotations: list[AnchorAnnotation] = []
    async with open_annotators(
        settings.models,
        folder=graded.folder,
        timeout_seconds=settings.timeout_seconds,
        meter=meter,
        gateway=gateway,
    ) as annotators:
        for unit in candidates:
            if meter.refusal is not None:
                break
            annotations.append(await annotate_anchor(unit, prompt, annotators))
    return tuple(annotations)


def _analysis_inputs(graded: Graded, row: Row) -> tuple[AnnotationInput, ...]:
    return analysis_annotation_inputs(row, graded.cases[row["case_id"]])


def _live_inputs(graded: Graded, row: Row) -> tuple[AnnotationInput, ...]:
    context_lines = graded.grading.live_context_lines
    text = load_judge_text(graded.experiment.language).live_subject
    return live_annotation_inputs(
        row, graded.cases[row["case_id"]], context_lines=context_lines, text=text
    )


def _chat_inputs(graded: Graded, row: Row) -> tuple[AnnotationInput, ...]:
    return chat_annotation_inputs(row, graded.cases[row["case_id"]])


def _subject_inputs(graded: Graded, row: Row) -> tuple[AnnotationInput, ...]:
    """회의·프로젝트 자리는 판정자가 보는 맥락과 산출을 그대로 싣습니다. 산출이 비면 입력 불충분입니다."""
    return tuple(
        AnnotationInput(
            row["condition"],
            row["case_id"],
            subject.unit_id,
            (("전사", subject.context), ("산출", subject.output)),
            missing=() if subject.output.strip() else ("산출",),
        )
        for _, subject in graded.units([row])
    )


_INPUTS_OF: dict[Workflow, _InputsOf] = {
    Workflow.ANALYSIS: _analysis_inputs,
    Workflow.LIVE: _live_inputs,
    Workflow.CHAT: _chat_inputs,
}
"""과제 6 이 입력을 따로 정한 자리입니다. 나머지 자리는 판정 단위의 맥락과 산출을 싣습니다."""

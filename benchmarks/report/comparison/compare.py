"""실행 폴더 둘을 나란히 놓고 지표마다 구간을 판정합니다.

**모델을 부르지 않습니다.** manifest·records·grades·grading 만 읽으므로 같은 폴더로 다시 만들면
같은 보고서가 나옵니다. 나란히 놓아도 되는지는 `benchmarks.report.comparison.alignment` 가 봅니다.
"""

from collections.abc import Container, Iterable
from dataclasses import dataclass
from pathlib import Path

from benchmarks.experiment.definition import load_experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.models.rubric import judge_resources, load_rubric
from benchmarks.grading.verification.state import VerificationState
from benchmarks.report.comparison.alignment import Alignment, ReportError, align_records
from benchmarks.report.measures.bands import BANDS, Band, load_bands
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.measure import Measure, Measured, is_short
from benchmarks.report.measures.quality import JUDGED_MEASURES
from heymoa.domain.value_objects.language import Language

__all__ = [
    "Line",
    "Report",
    "ReportError",
    "compare",
    "eligible_lines",
    "lines_without_baseline",
    "load_registered_bands",
    "load_skipped_workflows",
    "uninterpreted_measures",
]


@dataclass(frozen=True, slots=True)
class Line:
    """지표 한 줄입니다."""

    baseline: Measure
    candidate: Measure
    verdict: str
    """후보의 판정입니다. 양호·주의·불량·표본 부족·결측·구간 없음·기준선 없음 중 하나입니다."""

    source: str


@dataclass(frozen=True, slots=True)
class Report:
    baseline: Measured
    candidate: Measured
    lines: tuple[Line, ...]
    not_executed: tuple[tuple[str, str], ...]
    """이 실행기가 돌리지 않는 자리와 그 사유입니다."""

    notes: dict[str, str]
    """주의 구간 지표마다 사람이 적은 원인입니다."""

    alignment: Alignment
    """두 결과의 코드 커밋·프롬프트·정책·모델 설정 차이와 선언 밖 차이입니다."""

    @property
    def uninterpreted_measures(self) -> tuple[str, ...]:
        """주의 구간인데 원인이 안 적힌 지표입니다. 하나라도 있으면 보고서는 미해석입니다."""
        return uninterpreted_measures(self.lines, self.notes)


def uninterpreted_measures(lines: Iterable[Line], notes: Container[str]) -> tuple[str, ...]:
    """주의 구간인데 원인이 안 적힌 지표 이름입니다. 비교 보고서와 연구 보고서가 같은 규칙으로 셉니다."""
    return tuple(
        line.candidate.name
        for line in lines
        if line.verdict == "주의" and line.candidate.name not in notes
    )


def compare(
    baseline: Path,
    candidate: Path,
    datasets: Path,
    *,
    notes: dict[str, str],
    minimum_samples: int,
    verification: str | None = None,
) -> Report:
    """두 폴더의 지표를 이름으로 맞춰 나란히 놓습니다.

    Raises:
        ReportError: 자리·모드 부류·데이터셋 지문이 다르거나, 후보 정의가 사전등록한 구간 파일이
            없습니다.
    """
    definition = load_experiment(ExperimentFolder(candidate).definition)
    baseline_workflow = definition.baseline.lane.value if definition.baseline else None
    alignment = align_records(
        ExperimentRecord.read(baseline),
        ExperimentRecord.read(candidate),
        baseline_workflow=baseline_workflow,
    )
    left, right = measure_folder(baseline, datasets), measure_folder(candidate, datasets)
    bands = load_registered_bands(right)
    base = {measure.name: measure for measure in left.measures}
    cross_lane = bool(definition.baseline and definition.baseline.lane is not definition.workflow)
    lines = (
        lines_without_baseline(right, bands, minimum_samples)
        if cross_lane
        else tuple(
            Line(
                base[measure.name],
                measure,
                _verdict(base[measure.name], measure, bands.get(measure.name), minimum_samples),
                bands[measure.name].source if measure.name in bands else "",
            )
            for measure in right.measures
            if measure.name in base
        )
    )
    state = verification or right.verification
    return Report(
        left, right, eligible_lines(lines, state), load_skipped_workflows(), notes, alignment
    )


def eligible_lines(lines: tuple[Line, ...], verification: str) -> tuple[Line, ...]:
    """판정자가 검증되지 않았으면 그 판정자 등급에서 나온 지표를 채택 표에서 뺍니다."""
    if verification == VerificationState.VERIFIED.value:
        return lines
    return tuple(line for line in lines if line.candidate.name not in JUDGED_MEASURES)


def load_registered_bands(measured: Measured) -> dict[str, Band]:
    """후보 정의가 사전등록한 구간 파일을 읽습니다.

    Raises:
        ReportError: 그 파일이 없습니다.
    """
    path = BANDS.with_name(measured.bands)
    if not path.is_file():
        raise ReportError(f"후보 정의가 사전등록한 구간 파일이 없습니다: {measured.bands}")
    return load_bands(path)


def lines_without_baseline(
    measured: Measured, bands: dict[str, Band], minimum: int
) -> tuple[Line, ...]:
    """기준선 없이 후보 지표마다 판정한 줄입니다. 줄의 `baseline` 은 후보와 같은 값입니다."""
    return tuple(
        Line(
            measure,
            measure,
            _verdict_without_baseline(measure, bands.get(measure.name), minimum),
            bands[measure.name].source if measure.name in bands else "",
        )
        for measure in measured.measures
    )


def _verdict(baseline: Measure, candidate: Measure, band: Band | None, minimum_samples: int) -> str:
    if candidate.value is None:
        return "결측"
    if band is None:
        return "구간 없음"
    if is_short(candidate, minimum_samples):
        return "표본 부족"
    if not band.relative:
        return band.verdict(candidate.value)
    if is_short(baseline, minimum_samples):
        return "표본 부족"
    if not baseline.value:
        return "기준선 없음"
    return band.verdict(candidate.value / baseline.value)


def _verdict_without_baseline(measure: Measure, band: Band | None, minimum: int) -> str:
    """기준선 없이 판정합니다. 상대 구간은 기준선이 있어야 해서 판정하지 않습니다."""
    if measure.value is None:
        return "결측"
    if band is None:
        return "구간 없음"
    if band.relative:
        return "기준선 없음"
    if is_short(measure, minimum):
        return "표본 부족"
    return band.verdict(measure.value)


def load_skipped_workflows() -> tuple[tuple[str, str], ...]:
    rubrics = (
        load_rubric(path.stem)
        for path in sorted((judge_resources(Language.KO) / "rubrics").glob("*.yaml"))
        if path.stem != "scale"
    )
    skipped = tuple(
        (rubric.workflow, rubric.not_executed_reason) for rubric in rubrics if not rubric.executed
    )
    return (
        *skipped,
        ("retrieval", "벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음"),
    )

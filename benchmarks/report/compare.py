"""실행 폴더 둘을 나란히 놓고 지표마다 구간을 판정합니다.

**모델을 부르지 않습니다.** manifest·records·grades·grading 만 읽으므로 같은 폴더로 다시 만들면
같은 보고서가 나옵니다. **재생과 게이트웨이 실행을 같은 표에 놓지 않습니다** — 재생의 토큰은 녹음
당시 값이고 비용은 과금 없음이라, 섞으면 한쪽 열이 다른 것을 잽니다.
"""

from dataclasses import dataclass
from pathlib import Path

from benchmarks.grading.rubric import RUBRICS, load_rubric
from benchmarks.report.metrics import (
    BANDS,
    Band,
    Measure,
    Measured,
    is_short,
    load_bands,
    measure_folder,
)

__all__ = ["Line", "Report", "ReportError", "compare"]

_PAID_MODES = frozenset({"record", "live"})


class ReportError(ValueError):
    """보고서로 나란히 놓을 수 없는 폴더들입니다."""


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

    @property
    def uninterpreted(self) -> tuple[str, ...]:
        """주의 구간인데 원인이 안 적힌 지표입니다. 하나라도 있으면 보고서는 미해석입니다."""
        return tuple(
            line.candidate.name
            for line in self.lines
            if line.verdict == "주의" and line.candidate.name not in self.notes
        )


def compare(
    baseline: Path,
    candidate: Path,
    datasets: Path,
    *,
    notes: dict[str, str],
) -> Report:
    """두 폴더의 지표를 이름으로 맞춰 나란히 놓습니다.

    Raises:
        ReportError: 재생과 게이트웨이 실행을 섞었거나, 자리가 다르거나, 후보 정의가 사전등록한 구간
            파일이 없습니다.
    """
    left, right = measure_folder(baseline, datasets), measure_folder(candidate, datasets)
    if (left.mode in _PAID_MODES) != (right.mode in _PAID_MODES):
        raise ReportError(
            f"재생과 게이트웨이 실행을 같은 표에 놓지 않습니다: {left.mode}·{right.mode}"
        )
    if left.workflow != right.workflow:
        raise ReportError(f"자리가 다른 실행입니다: {left.workflow}·{right.workflow}")
    bands_path = BANDS.with_name(right.bands)
    if not bands_path.is_file():
        raise ReportError(f"후보 정의가 사전등록한 구간 파일이 없습니다: {right.bands}")
    bands = load_bands(bands_path)
    base = {measure.name: measure for measure in left.measures}
    lines = tuple(
        Line(
            base[measure.name],
            measure,
            _verdict(base[measure.name], measure, bands.get(measure.name)),
            bands[measure.name].source if measure.name in bands else "",
        )
        for measure in right.measures
        if measure.name in base
    )
    return Report(left, right, lines, _not_executed(), notes)


def _verdict(baseline: Measure, candidate: Measure, band: Band | None) -> str:
    if candidate.value is None:
        return "결측"
    if band is None:
        return "구간 없음"
    if is_short(candidate):
        return "표본 부족"
    if not band.relative:
        return band.verdict(candidate.value)
    if is_short(baseline):
        return "표본 부족"
    if not baseline.value:
        return "기준선 없음"
    return band.verdict(candidate.value / baseline.value)


def _not_executed() -> tuple[tuple[str, str], ...]:
    rubrics = (
        load_rubric(path.stem) for path in sorted(RUBRICS.glob("*.yaml")) if path.stem != "scale"
    )
    skipped = tuple(
        (rubric.workflow, rubric.not_executed_reason) for rubric in rubrics if not rubric.executed
    )
    return (
        *skipped,
        ("retrieval", "벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음"),
    )

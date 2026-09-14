"""발행 한 번이 결과 폴더에서 모아 보고서로 넘기는 값 묶음입니다.

발행이 한 번에 같이 만들고 보고서가 같이 읽어서 클래스 여럿을 한 파일에 둡니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.datasets.card import DatasetCard
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.grading.grades import GradeRecord
from benchmarks.report.comparison.alignment import Alignment, align_records
from benchmarks.report.comparison.compare import Line, uninterpreted_measures
from benchmarks.report.measures.bands import Band
from benchmarks.report.measures.measure import Measure, Measured

__all__ = ["NOT_RECORDED", "Example", "Note", "Publication", "Side", "Sources", "to_record_text"]


NOT_RECORDED = "기록 없음"
"""manifest 에 없거나 빈 필드의 칸입니다. 앞선 실행의 기록에는 나중에 더한 필드가 없습니다."""


@dataclass(frozen=True, slots=True)
class Sources:
    """발행이 읽는 결과 폴더입니다."""

    candidate: Path
    baseline: Path | None = None
    verification: Path | None = None
    """판정자를 검증한 폴더입니다. 비면 후보 폴더의 검증을 씁니다."""


@dataclass(frozen=True, slots=True)
class Note:
    """주의 구간 지표 하나의 해석입니다."""

    text: str
    drafted_by: str | None
    """초안을 쓴 모델입니다. 사람이 썼으면 해당 없음입니다."""


@dataclass(frozen=True, slots=True)
class Example:
    grade: GradeRecord
    content_sha: str
    body: str | None
    """산출과 판정 이유입니다. 재배포할 수 없는 데이터셋이면 해당 없음입니다."""


@dataclass(frozen=True, slots=True)
class Side:
    """결과 폴더 하나입니다."""

    folder: Path
    experiment: Experiment
    record: ExperimentRecord
    grading: dict[str, Any] | None
    storage: dict[str, Any] | None
    """결과 보관 영수증입니다. 올리지 않았으면 해당 없음입니다."""

    ledger_fed: frozenset[bool]
    """근사 원장을 적은 기록 행마다 앞 명제를 다음 스냅숏에 실었나입니다. 근사 원장이 없으면 비어 있습니다."""

    fingerprint: str


def to_record_text(value: object) -> str:
    """manifest 값을 칸 하나로 적습니다. 비었으면 기록 없음입니다."""
    if value in (None, "", {}, []):
        return NOT_RECORDED
    return (
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )


@dataclass(frozen=True, slots=True)
class Publication:
    """보고서 한 장에 싣는 것 전부입니다."""

    sources: Sources
    slug: Path
    """`<lane>/<시작 시각 UTC>-<실험>` 입니다."""

    candidate: Side
    baseline: Side | None
    card: DatasetCard
    measured: Measured
    verification: Measured
    lines: tuple[Line, ...]
    """기준선이 없으면 줄의 `baseline` 은 후보와 같은 값이고 보고서가 그 열을 싣지 않습니다."""

    bands: dict[str, Band]
    grades: tuple[GradeRecord, ...]
    examples: tuple[Example, ...]
    notes: dict[str, Note]
    not_executed: tuple[tuple[str, str], ...]
    claims: tuple[Measure, ...]
    """제품 산출 주장의 라벨 분포입니다. 주장 판정을 남기지 않은 폴더는 비어 있습니다."""

    rules: tuple[Measure, ...]
    """규칙 층 판정의 통과·위반·미적용·판정자 몫 수입니다. 규칙 층을 남기지 않은 폴더는 비어 있습니다."""

    @property
    def alignment(self) -> Alignment | None:
        """두 결과의 차이입니다. `report` 와 같은 규칙으로 셉니다. 기준선이 없으면 해당 없음입니다."""
        if self.baseline is None:
            return None
        reference = self.candidate.experiment.baseline
        baseline_workflow = reference.lane.value if reference else None
        return align_records(
            self.baseline.record,
            self.candidate.record,
            baseline_workflow=baseline_workflow,
        )

    @property
    def uninterpreted_measures(self) -> tuple[str, ...]:
        """주의 구간인데 해석이 없는 지표입니다."""
        return uninterpreted_measures(self.lines, self.notes)

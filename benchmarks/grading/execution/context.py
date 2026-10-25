"""채점할 실행 폴더를 읽어 만든 문맥입니다."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.budget.meter import Budget, Meter
from benchmarks.experiment.adapters import CASE_LOADERS
from benchmarks.experiment.definition import Experiment, load_experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.judging import ClaimCounts
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.seats import RUBRIC_OF, subjects_of
from benchmarks.grading.understanding import UnderstandingOutcome
from benchmarks.grading.units.layer import UnitsOutcome
from benchmarks.settings import GradingSettings


@dataclass(frozen=True, slots=True)
class Graded:
    """채점할 실행 폴더와 케이스를 읽어 둔 문맥입니다."""

    folder: Path
    experiment: Experiment
    sequence: int
    cases: dict[str, Any]
    rows: tuple[Row, ...]
    grading: GradingSettings
    case_content_shas: dict[str, str | None] | None = None

    @property
    def rubric(self) -> str:
        return RUBRIC_OF[self.experiment.workflow]

    def ok_rows(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row["ok"])

    def units(self, rows: Iterable[Row]) -> Iterator[tuple[Row, Subject]]:
        text = load_judge_text(self.experiment.language)
        unpack = subjects_of(self.experiment.workflow, self.grading, text)
        for row in rows:
            for subject in unpack(row, self.cases[row["case_id"]]):
                yield row, subject


@dataclass(frozen=True, slots=True)
class GradingOutcome:
    """채점 한 번의 결과입니다."""

    graded: int
    missing: int
    stopped_by: str
    claims: ClaimCounts = ClaimCounts(0, 0)
    units: UnitsOutcome | None = None
    """정답이 있는 실시간 실행의 정답 대조입니다. 정답이 없거나 다른 자리면 None 입니다."""

    understanding: UnderstandingOutcome | None = None
    """영어 회의 요약 실행의 핵심 이해 판정입니다. 다른 자리·언어면 None 입니다."""


def load_graded(folder: Path, datasets: Path, grading: GradingSettings) -> Graded:
    directory = ExperimentFolder(folder)
    experiment = load_experiment(directory.definition)
    record = ExperimentRecord.read(folder)
    loaded = CASE_LOADERS[experiment.workflow](experiment.dataset, datasets)
    rows = directory.rows()
    return Graded(
        folder=folder,
        experiment=experiment,
        sequence=record.sequence,
        cases=dict(loaded.cases),
        rows=rows,
        grading=grading,
        case_content_shas=record.case_content_shas,
    )


def judge_meter(graded: Graded, purpose: str, budget: Budget | None) -> Meter:
    """실험과 호출 목적을 가른 판정자 계측입니다."""
    return Meter(f"{graded.experiment.name}:{purpose}", graded.sequence, budget)

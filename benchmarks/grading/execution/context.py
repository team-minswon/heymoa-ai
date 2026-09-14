"""채점할 실행 폴더를 읽어 만든 문맥입니다."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.budget.meter import Budget, Meter
from benchmarks.datasets.fingerprint import content_sha_of
from benchmarks.experiment.adapters import CASE_LOADERS, CASE_SELECTORS
from benchmarks.experiment.candidate_evidence import CandidateRunBinding
from benchmarks.experiment.definition import Experiment, load_experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.claims.judging import ClaimCounts
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.seats import RUBRIC_OF, subjects_of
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
    candidate_binding: CandidateRunBinding | None = None
    case_content_shas: dict[str, str | None] | None = None

    @property
    def rubric(self) -> str:
        return RUBRIC_OF[self.experiment.workflow]

    def ok_rows(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row["ok"])

    def units(self, rows: Iterable[Row]) -> Iterator[tuple[Row, Subject]]:
        unpack = subjects_of(self.experiment.workflow, self.grading)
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


def load_graded(folder: Path, datasets: Path, grading: GradingSettings) -> Graded:
    directory = ExperimentFolder(folder)
    experiment = load_experiment(directory.definition)
    record = ExperimentRecord.read(folder)
    binding = _candidate_binding(experiment, record)
    loaded = (
        CASE_SELECTORS[experiment.workflow](experiment.dataset, datasets, binding.case_ids)
        if binding is not None
        else CASE_LOADERS[experiment.workflow](experiment.dataset, datasets)
    )
    rows = directory.rows()
    if binding is not None and {str(row.get("case_id")) for row in rows} != set(binding.case_ids):
        raise ValueError("candidate grading records가 동결된 phase case IDs와 다릅니다")
    if binding is not None:
        if record.case_content_shas != binding.case_content_shas:
            raise ValueError("candidate grading manifest의 transcript case_content_shas가 다릅니다")
        samples = datasets / "samples" / experiment.dataset
        actual = {
            case_id: content_sha_of(samples / f"{case_id}.json") for case_id in binding.case_ids
        }
        if actual != binding.case_content_shas:
            raise ValueError("candidate grading transcript bytes가 실행 binding과 다릅니다")
    return Graded(
        folder=folder,
        experiment=experiment,
        sequence=record.sequence,
        cases=dict(loaded.cases),
        rows=rows,
        grading=grading,
        candidate_binding=binding,
        case_content_shas=record.case_content_shas,
    )


def _candidate_binding(
    experiment: Experiment, record: ExperimentRecord
) -> CandidateRunBinding | None:
    if experiment.candidate_bundle is None:
        return None
    binding = CandidateRunBinding.model_validate(record.candidate_binding)
    phase = experiment.phase.value if experiment.phase is not None else ""
    if binding.phase != phase or (
        experiment.comparison_identity is not None
        and binding.comparison_identity != experiment.comparison_identity
    ):
        raise ValueError("candidate grading manifest의 phase·comparison binding이 다릅니다")
    return binding


def judge_meter(graded: Graded, purpose: str, budget: Budget | None) -> Meter:
    """실험과 호출 목적을 가른 판정자 계측입니다."""
    return Meter(f"{graded.experiment.name}:{purpose}", graded.sequence, budget)

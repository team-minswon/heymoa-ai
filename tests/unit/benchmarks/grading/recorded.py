"""채점 테스트가 쓰는 실행 폴더를 기록 줄에서 만듭니다. 제품을 돌리지 않습니다."""

from pathlib import Path

from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder, Row

__all__ = ["recorded_folder"]


def recorded_folder(
    tmp_path: Path, workflow: str, dataset: str, rows: list[Row], language: str = "ko"
) -> Path:
    """조건 `baseline` 하나로 `rows` 를 기록한 폴더입니다. 줄마다 조건과 자리를 채웁니다."""
    experiment = Experiment.model_validate(
        {
            "name": "claims-probe",
            "kind": "probe",
            "workflow": workflow,
            "variable": "prompt",
            "dataset": dataset,
            "conditions": [{"name": "baseline"}],
            "language": language,
        }
    )
    folder = tmp_path / "e001"
    directory = ExperimentFolder(folder)
    directory.open(experiment)
    for row in rows:
        directory.append({"condition": "baseline", "workflow": workflow} | row)
    ExperimentRecord(
        "claims-probe", 1, "probe", workflow, "prompt", dataset, "replay", len(rows)
    ).write(folder)
    return folder

"""보고서 테스트가 쓰는 실행 폴더를 손으로 만듭니다. 모델도 실행기도 부르지 않습니다."""

import json
from pathlib import Path
from typing import Any

from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog, GradeRecord

__all__ = ["make_folder"]


def make_folder(
    root: Path,
    name: str,
    *,
    mode: str = "record",
    workflow: str = "analysis",
    variable: str = "prompt",
    dataset: str = "synthetic-meetings-2",
    grades: tuple[int | None, ...] = (),
    tags: tuple[str, ...] = (),
    usage: dict[str, Any] | None = None,
    actual: int = 2,
    failed: int = 0,
    bands: str = "bands-initial.yaml",
    bands_reason: str | None = None,
) -> Path:
    # 정의·manifest·등급이 서로 맞물리는 완성된 결과 폴더를 한 fixture 조립에서 보여 줍니다.
    folder = root / name
    experiment = Experiment.model_validate(
        {
            "name": "probe",
            "kind": "probe",
            "workflow": workflow,
            "variable": variable,
            "dataset": dataset,
            "mode": mode,
            "conditions": [{"name": "baseline"}],
            "bands": bands,
            "bands_reason": bands_reason,
        }
    )
    ExperimentFolder(folder).open(experiment)
    ExperimentRecord(
        "probe",
        1,
        "probe",
        workflow,
        variable,
        dataset,
        mode,
        actual + failed,
        actual=actual,
        failed=failed,
        usage={"product": usage or {}},
        finished_at="2026-09-12T00:00:00+00:00",
    ).write(folder)
    log = GradeLog(folder)
    log.reset()
    for index, grade in enumerate(grades):
        tag = tags[index] if index < len(tags) else "없음"
        log.append(
            GradeRecord(
                "baseline", "c", f"u{index}", "analysis-item", grade, tag if grade else None, "이유"
            )
        )
    if grades:
        (folder / "grading.json").write_text(json.dumps({"usage": {"judge": {}}}), encoding="utf-8")
    return folder

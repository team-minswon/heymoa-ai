"""연구 보고서 폴더를 씁니다."""

import shutil
from pathlib import Path

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.publication.contents import Publication

__all__ = ["write_publication"]


_PROMPT_OVERRIDE = "prompt_fallbacks."
"""조건이 프롬프트 본문을 덮어쓰는 경로의 머리입니다(`benchmarks/experiment/overrides.py`)."""


def write_publication(publication: Publication, markdown: str, reports: Path) -> Path:
    """보고서 폴더를 새로 씁니다. 같은 이름의 앞 발행을 지웁니다 — 남기면 이번에 없는 프롬프트 파일이 섞입니다."""
    target = reports / publication.slug
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    (target / "report.md").write_text(markdown, encoding="utf-8")
    candidate = publication.candidate
    (target / "definition.yaml").write_bytes(
        ExperimentFolder(candidate.folder).definition.read_bytes()
    )
    if publication.baseline is not None:
        baseline_definition = ExperimentFolder(publication.baseline.folder).definition
        (target / "baseline-definition.yaml").write_bytes(baseline_definition.read_bytes())
    for condition in candidate.experiment.conditions:
        for path, value in sorted(condition.overrides.items()):
            if path.startswith(_PROMPT_OVERRIDE) and isinstance(value, str):
                prompt = (
                    target
                    / "prompts"
                    / f"{condition.name}-{path.removeprefix(_PROMPT_OVERRIDE)}.md"
                )
                prompt.parent.mkdir(exist_ok=True)
                prompt.write_text(value, encoding="utf-8")
    return target

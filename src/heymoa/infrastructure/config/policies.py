from importlib import resources
from pathlib import Path

import yaml

from heymoa.application.policies.sections import AnalysisPolicy

__all__ = ["SECTIONS_FILE", "load_analysis_policy"]

SECTIONS_FILE = "sections.yml"


def load_analysis_policy(path: Path | None = None) -> AnalysisPolicy:
    """`path`를 주면 그 파일을, 안 주면 패키지에 담긴 것을 읽습니다."""
    raw = path.read_text(encoding="utf-8") if path else _packaged(SECTIONS_FILE)
    return AnalysisPolicy.model_validate(yaml.safe_load(raw))


def _packaged(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")

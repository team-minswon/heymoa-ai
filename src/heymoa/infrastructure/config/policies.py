from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, RootModel

from heymoa.application.policies.chat import ChatPolicy
from heymoa.application.policies.sections import AnalysisPolicy

__all__ = [
    "PROFILES_FILE",
    "PROMPTS_FILE",
    "SECTIONS_FILE",
    "load_analysis_policy",
    "load_chat_policy",
    "load_prompts",
]

SECTIONS_FILE = "sections.yml"
PROFILES_FILE = "profiles.yml"
PROMPTS_FILE = "prompts.yml"


def load_analysis_policy(path: Path | None = None) -> AnalysisPolicy:
    return _load(AnalysisPolicy, SECTIONS_FILE, path)


def load_chat_policy(path: Path | None = None) -> ChatPolicy:
    return _load(ChatPolicy, PROFILES_FILE, path)


def load_prompts(path: Path | None = None) -> dict[str, str]:
    return _load(PromptFallbacks, PROMPTS_FILE, path).root


class PromptFallbacks(RootModel[dict[str, str]]):
    pass


def _load[P: BaseModel](policy: type[P], name: str, path: Path | None) -> P:
    """`path`를 주면 그 파일을, 안 주면 패키지에 담긴 것을 읽습니다."""
    raw = path.read_text(encoding="utf-8") if path else _packaged(name)
    return policy.model_validate(yaml.safe_load(raw))


def _packaged(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")

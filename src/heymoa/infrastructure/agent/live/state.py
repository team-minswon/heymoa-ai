from typing import Final, TypedDict

from heymoa.application.dto.live import ModelInput
from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.infrastructure.agent.live.model_io.output import Parsed

__all__ = [
    "INPUT",
    "OUTPUT",
    "PROMPT_VERSION",
    "RESULT",
    "RUN_KEY",
    "SNAPSHOT",
    "LiveContextState",
]

SNAPSHOT: Final = "snapshot"
RUN_KEY: Final = "run_key"
INPUT: Final = "input"
OUTPUT: Final = "output"
PROMPT_VERSION: Final = "prompt_version"
RESULT: Final = "result"


class LiveContextState(TypedDict, total=False):
    """`input` 이 모델이 본 것 전부이고, 해석은 그 같은 객체로 번호를 되돌립니다."""

    snapshot: ClassificationSnapshot
    run_key: str
    input: ModelInput
    output: Parsed
    prompt_version: str
    result: ClassificationResult

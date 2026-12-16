from typing import Final, TypedDict

from heymoa.application.dto.live import ClassificationResultDto, LiveSnapshotDto, ModelInputDto
from heymoa.application.services.live.precision import PrecisionOutcome
from heymoa.infrastructure.agent.live.model_io.output import Parsed

__all__ = [
    "INPUT",
    "OUTPUT",
    "PRECISION",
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
PRECISION: Final = "precision"


class LiveContextState(TypedDict, total=False):
    """실시간 그래프의 상태입니다. `input` 이 모델이 본 것 전부입니다."""

    snapshot: LiveSnapshotDto
    run_key: str
    input: ModelInputDto
    output: Parsed
    prompt_version: str
    result: ClassificationResultDto
    precision: PrecisionOutcome
    """정밀 판정 결과입니다. 정밀 판정을 불렀을 때만 있습니다."""

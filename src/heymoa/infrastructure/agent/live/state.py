from typing import Final, TypedDict

from heymoa.application.dto.live import ClassificationResult, LiveSnapshot, ModelInput
from heymoa.application.services.live.precision import PrecisionOutcome
from heymoa.infrastructure.agent.live.model_io.candidate_output import ParsedCandidateOutput
from heymoa.infrastructure.agent.live.model_io.output import Parsed

__all__ = [
    "DEADLINE",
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
DEADLINE: Final = "deadline"


class LiveContextState(TypedDict, total=False):
    """`input` 이 모델이 본 것 전부이고, 해석은 그 같은 객체로 번호를 되돌립니다."""

    snapshot: LiveSnapshot
    run_key: str
    input: ModelInput
    output: Parsed | ParsedCandidateOutput
    prompt_version: str
    result: ClassificationResult
    precision: PrecisionOutcome
    """정밀 판정을 불렀을 때만 있습니다. 관측이 판정 수와 실패를 읽습니다."""
    deadline: float
    """부른 쪽의 마감(anyio 시계)입니다. 노드는 별도 태스크에서 돌아 부른 쪽 마감을 직접 못 봅니다."""

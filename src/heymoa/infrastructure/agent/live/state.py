from typing import Final, TypedDict

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.infrastructure.agent.live.contract.output import Parsed
from heymoa.infrastructure.agent.live.contract.project import ProjectedOutput
from heymoa.infrastructure.agent.live.inputs.context import RenderedContext
from heymoa.infrastructure.agent.live.inputs.retrieve import Retrieved

__all__ = [
    "CONTEXT",
    "OUTPUT",
    "PROJECTED",
    "PROMPT_VERSION",
    "RESULT",
    "RETRIEVED",
    "RUN_KEY",
    "SNAPSHOT",
    "LiveContextState",
]

SNAPSHOT: Final = "snapshot"
RUN_KEY: Final = "run_key"
CONTEXT: Final = "context"
RETRIEVED: Final = "retrieved"
OUTPUT: Final = "output"
PROJECTED: Final = "projected"
PROMPT_VERSION: Final = "prompt_version"
RESULT: Final = "result"


class LiveContextState(TypedDict, total=False):
    snapshot: ClassificationSnapshot
    run_key: str
    context: RenderedContext
    retrieved: Retrieved
    output: Parsed
    projected: ProjectedOutput
    prompt_version: str
    result: ClassificationResult

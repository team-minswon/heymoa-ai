from typing import Final, TypedDict

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.schema import RawModelOutput
from heymoa.infrastructure.agent.live.shortlist import ShortlistResult

__all__ = [
    "CONTEXT",
    "OUTPUT",
    "PROMPT_VERSION",
    "RESULT",
    "RUN_KEY",
    "SHORTLIST",
    "SNAPSHOT",
    "LiveContextState",
]

SNAPSHOT: Final = "snapshot"
RUN_KEY: Final = "run_key"
CONTEXT: Final = "context"
SHORTLIST: Final = "shortlist"
OUTPUT: Final = "output"
PROMPT_VERSION: Final = "prompt_version"
RESULT: Final = "result"


class LiveContextState(TypedDict, total=False):
    snapshot: ClassificationSnapshot
    run_key: Tsid
    context: RenderedContext
    shortlist: ShortlistResult
    output: RawModelOutput
    prompt_version: str
    result: ClassificationResult

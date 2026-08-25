from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.application.dto.live_context import (
    ClassificationSnapshot,
    JsonValue,
    ResolvedDelta,
)
from heymoa.application.services.live.context import RenderedContext
from heymoa.application.services.live.shortlist import ShortlistResult
from heymoa.domain.value_objects.live_context import DropReason

__all__ = ["DeltaOutcome", "LiveContextModel", "ModelClassification"]


@dataclass(frozen=True, slots=True)
class DeltaOutcome:
    """`delta`와 `drop_reason` 중 정확히 하나만 채웁니다."""

    output_ordinal: int
    raw: JsonValue
    delta: ResolvedDelta | None
    drop_reason: DropReason | None
    semantic_units: int


@dataclass(frozen=True, slots=True)
class ModelClassification:
    """예산을 적용하기 전의 모델 호출 결과입니다."""

    outcomes: tuple[DeltaOutcome, ...]
    model_version: str
    prompt_version: str


class LiveContextModel(ABC):
    """전사와 후보를 모델에게 보이고 ID로 해소된 delta를 받아옵니다."""

    @abstractmethod
    async def classify(
        self,
        snapshot: ClassificationSnapshot,
        context: RenderedContext,
        shortlist: ShortlistResult,
        *,
        run_key: str,
    ) -> ModelClassification:
        """모델이 답을 못 주면 빈 결과로 바꾸지 않고 예외를 올립니다."""

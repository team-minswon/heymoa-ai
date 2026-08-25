from heymoa.application.dto.live_context import ClassificationResult, DroppedDelta, ResolvedDelta
from heymoa.application.interfaces.live.model import ModelClassification
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.context import RenderedContext
from heymoa.application.services.live.shortlist import ShortlistResult
from heymoa.domain.value_objects.live_context import DropReason

__all__ = ["within_budget"]


def within_budget(
    classified: ModelClassification,
    context: RenderedContext,
    shortlist: ShortlistResult,
    policy: ClassificationPolicy,
    tokenizer_version: str,
) -> ClassificationResult:
    """예산에 들어오는 것만 받고 나머지는 이유와 함께 버립니다.

    예산을 넘는 delta에서 멈추지 않고 뒤의 작은 delta를 남은 예산에 넣습니다. 멈추면
    모델이 낸 순서가 결과를 좌우합니다. `RESOLVE`는 결과를 잘라 맞추지 않고 전체를
    버립니다.
    """
    accepted: list[ResolvedDelta] = []
    drops: list[DroppedDelta] = []
    units = 0
    limit_hit = False

    for outcome in classified.outcomes:
        if outcome.drop_reason is not None:
            drops.append(DroppedDelta(outcome.output_ordinal, outcome.drop_reason, outcome.raw))
            continue
        if outcome.delta is None:
            raise RuntimeError("버리지도 받지도 못한 delta가 있습니다")
        if units + outcome.semantic_units > policy.max_deltas:
            drops.append(
                DroppedDelta(outcome.output_ordinal, DropReason.SEMANTIC_UNIT_LIMIT, outcome.raw)
            )
            limit_hit = True
            continue
        accepted.append(outcome.delta)
        units += outcome.semantic_units

    return ClassificationResult(
        raw_delta_count=len(classified.outcomes),
        deltas=tuple(accepted),
        drops=tuple(drops),
        line_map=context.line_map,
        shortlist=shortlist.items,
        partial_invalid=bool(drops),
        semantic_unit_count=units,
        raw_delta_saturated=len(classified.outcomes) == policy.max_deltas,
        semantic_unit_saturated=units == policy.max_deltas or limit_hit,
        model_version=classified.model_version,
        prompt_version=classified.prompt_version,
        tokenizer_version=tokenizer_version,
        shortlist_version=policy.shortlist_version,
    )

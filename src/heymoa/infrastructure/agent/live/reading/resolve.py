from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import TypeAdapter, ValidationError

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
    DroppedDelta,
    JsonValue,
    RenderedLine,
    ResolvedDelta,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import DropReason
from heymoa.infrastructure.agent.live.contract.project import ProjectedOutput
from heymoa.infrastructure.agent.live.contract.wire import ModelDelta
from heymoa.infrastructure.agent.live.inputs.context import RenderedContext
from heymoa.infrastructure.agent.live.inputs.retrieve import Retrieved
from heymoa.infrastructure.agent.live.reading.transformation import resolve_delta
from heymoa.infrastructure.agent.live.reading.validation import InvalidDeltaError

__all__ = ["resolve"]

_MODEL_DELTA: TypeAdapter[ModelDelta] = TypeAdapter(ModelDelta)


class _Versions(Protocol):
    @property
    def model_version(self) -> str: ...

    @property
    def prompt_version(self) -> str: ...

    @property
    def tokenizer_version(self) -> str: ...

    @property
    def shortlist_version(self) -> str: ...


@dataclass(frozen=True, slots=True)
class _Parsed:
    output_ordinal: int
    raw: JsonValue
    model: ModelDelta | None
    parse_drop: DropReason | None = None


@dataclass(frozen=True, slots=True)
class _Resolution:
    deltas: tuple[ResolvedDelta, ...]
    drops: tuple[DroppedDelta, ...]
    semantic_units: int
    unit_limit_drop: bool


def resolve(
    projected: ProjectedOutput,
    snapshot: ClassificationSnapshot,
    context: RenderedContext,
    retrieved: Retrieved,
    versions: _Versions,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ClassificationResult:
    """투영된 wire delta 를 계약에 비추어 확정합니다.

    연산 이름은 `project.py` 가 이미 파생했습니다. 여기서 남는 일은 계약 검증뿐입니다 —
    참조가 실재하는지, revision 이 맞는지, content 가 예산 안인지.
    """
    retrieved_ordinals = {head.ordinal for head in retrieved.heads}
    heads = {
        head.ordinal: head for head in snapshot.candidates if head.ordinal in retrieved_ordinals
    }
    parsed = tuple(_parse(index, raw) for index, raw in enumerate(projected.deltas))
    lines = {line.line: line for line in context.line_map}
    resolution = _collect(parsed, heads, lines, tokenizer, policy)
    return _result(projected, resolution, context, retrieved, versions, policy)


def _collect(
    parsed: tuple[_Parsed, ...],
    heads: dict[int, CandidateHead],
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> _Resolution:
    target_counts = Counter(
        item.model.target_ordinal
        for item in parsed
        if item.model is not None and hasattr(item.model, "target_ordinal")
    )
    accepted: list[ResolvedDelta] = []
    drops: list[DroppedDelta] = []
    semantic_units = 0
    unit_limit_drop = False
    for item in parsed:
        delta, drop, weight = _resolve_item(item, target_counts, heads, lines, tokenizer, policy)
        if drop is not None:
            drops.append(drop)
            continue
        if semantic_units + weight > policy.max_deltas:
            drops.append(
                DroppedDelta(item.output_ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw)
            )
            unit_limit_drop = True
            continue
        if delta is None:
            raise RuntimeError("drop이 없는 resolved delta가 비어 있습니다")
        accepted.append(delta)
        semantic_units += weight
    return _Resolution(tuple(accepted), tuple(drops), semantic_units, unit_limit_drop)


def _resolve_item(
    item: _Parsed,
    target_counts: Counter[int],
    heads: dict[int, CandidateHead],
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ResolvedDelta | None, DroppedDelta | None, int]:
    if item.parse_drop is not None:
        return None, DroppedDelta(item.output_ordinal, item.parse_drop, item.raw), 0
    model = item.model
    if model is None:
        raise RuntimeError("parse drop이 없는 model delta가 비어 있습니다")
    target = getattr(model, "target_ordinal", None)
    if target is not None and target_counts[target] > 1:
        return None, DroppedDelta(item.output_ordinal, DropReason.DUPLICATE_TARGET, item.raw), 0
    try:
        delta, weight = resolve_delta(item.output_ordinal, model, heads, lines, tokenizer, policy)
    except InvalidDeltaError as error:
        return None, DroppedDelta(item.output_ordinal, error.reason, item.raw), 0
    return delta, None, weight


def _result(
    projected: ProjectedOutput,
    resolution: _Resolution,
    context: RenderedContext,
    retrieved: Retrieved,
    versions: _Versions,
    policy: ClassificationPolicy,
) -> ClassificationResult:
    semantic_saturated = (
        resolution.semantic_units == policy.max_deltas or resolution.unit_limit_drop
    )
    # 투영이 낸 drop(어느 배열에도 안 들어간 명제)을 계약 drop 과 같은 자리에 둡니다.
    drops = (*resolution.drops, *projected.drops)

    return ClassificationResult(
        # server 가 `deltas + drops` 로 다시 계산합니다. 다르면 apply 전체가 거절됩니다.
        raw_delta_count=projected.raw_count,
        deltas=resolution.deltas,
        drops=drops,
        line_map=context.line_map,
        shortlist=retrieved.items,
        partial_invalid=bool(drops),
        semantic_unit_count=resolution.semantic_units,
        raw_delta_saturated=projected.raw_count == policy.max_deltas,
        semantic_unit_saturated=semantic_saturated,
        model_version=versions.model_version,
        prompt_version=versions.prompt_version,
        tokenizer_version=versions.tokenizer_version,
        shortlist_version=versions.shortlist_version,
        # 투영이 나른 것을 그대로 둡니다. 기록층만 읽습니다.
        analysis=projected.analysis,
    )


def _parse(output_ordinal: int, raw: JsonValue) -> _Parsed:
    try:
        return _Parsed(output_ordinal, raw, _MODEL_DELTA.validate_python(raw))
    except ValidationError as error:
        reason = (
            DropReason.INVALID_EVIDENCE_ROLE
            if "evidence role이 operation과 맞지 않습니다" in str(error)
            else DropReason.SCHEMA_INVALID
        )
        return _Parsed(output_ordinal, raw, None, reason)

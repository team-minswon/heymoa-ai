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
from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.schema import (
    ModelDelta,
    RawModelOutput,
)
from heymoa.infrastructure.agent.live.shortlist import ShortlistResult
from heymoa.infrastructure.agent.live.transformation import resolve_delta
from heymoa.infrastructure.agent.live.validation import InvalidDeltaError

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
    output: RawModelOutput,
    snapshot: ClassificationSnapshot,
    context: RenderedContext,
    shortlist: ShortlistResult,
    versions: _Versions,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ClassificationResult:
    raw_deltas = tuple(output.deltas)
    parsed = tuple(_parse(index, raw) for index, raw in enumerate(raw_deltas))
    shortlisted_ordinals = {head.ordinal for head in shortlist.heads}
    heads = {
        head.ordinal: head for head in snapshot.candidates if head.ordinal in shortlisted_ordinals
    }
    lines = {line.line: line for line in context.line_map}
    resolution = _collect(parsed, heads, lines, tokenizer, policy)
    return _result(raw_deltas, resolution, context, shortlist, versions, policy)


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
    raw_deltas: tuple[JsonValue, ...],
    resolution: _Resolution,
    context: RenderedContext,
    shortlist: ShortlistResult,
    versions: _Versions,
    policy: ClassificationPolicy,
) -> ClassificationResult:
    semantic_saturated = (
        resolution.semantic_units == policy.max_deltas or resolution.unit_limit_drop
    )

    return ClassificationResult(
        raw_delta_count=len(raw_deltas),
        deltas=resolution.deltas,
        drops=resolution.drops,
        line_map=context.line_map,
        shortlist=shortlist.items,
        partial_invalid=bool(resolution.drops),
        semantic_unit_count=resolution.semantic_units,
        raw_delta_saturated=len(raw_deltas) == policy.max_deltas,
        semantic_unit_saturated=semantic_saturated,
        model_version=versions.model_version,
        prompt_version=versions.prompt_version,
        tokenizer_version=versions.tokenizer_version,
        shortlist_version=versions.shortlist_version,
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

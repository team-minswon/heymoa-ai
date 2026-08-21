from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from unicodedata import normalize

from pydantic import TypeAdapter, ValidationError

from heymoa.application.dto.live_context import (
    AmendDelta,
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
    CorrectDelta,
    CreateDelta,
    DroppedDelta,
    JsonValue,
    ReaffirmDelta,
    RenderedLine,
    ResolvedDelta,
    ResolveDelta,
    ResolvedEvidence,
    ResolveResult,
    RetractDelta,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    DropReason,
    EvidenceRole,
    LineSource,
)
from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.schema import (
    AmendDelta as ModelAmendDelta,
)
from heymoa.infrastructure.agent.live.schema import (
    CorrectDelta as ModelCorrectDelta,
)
from heymoa.infrastructure.agent.live.schema import (
    CreateDelta as ModelCreateDelta,
)
from heymoa.infrastructure.agent.live.schema import (
    Evidence as ModelEvidence,
)
from heymoa.infrastructure.agent.live.schema import (
    ModelDelta,
    RawModelOutput,
)
from heymoa.infrastructure.agent.live.schema import (
    ReaffirmDelta as ModelReaffirmDelta,
)
from heymoa.infrastructure.agent.live.schema import (
    ResolveDelta as ModelResolveDelta,
)
from heymoa.infrastructure.agent.live.schema import (
    RetractDelta as ModelRetractDelta,
)
from heymoa.infrastructure.agent.live.shortlist import ShortlistResult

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


class _InvalidDeltaError(Exception):
    def __init__(self, reason: DropReason) -> None:
        self.reason = reason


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
    target_counts = Counter(
        item.model.target_ordinal
        for item in parsed
        if item.model is not None and hasattr(item.model, "target_ordinal")
    )
    shortlisted_ordinals = {head.ordinal for head in shortlist.heads}
    heads = {
        head.ordinal: head for head in snapshot.candidates if head.ordinal in shortlisted_ordinals
    }
    lines = {line.line: line for line in context.line_map}
    accepted: list[ResolvedDelta] = []
    drops: list[DroppedDelta] = []
    semantic_units = 0
    unit_limit_drop = False

    for item in parsed:
        if item.parse_drop is not None:
            drops.append(DroppedDelta(item.output_ordinal, item.parse_drop, item.raw))
            continue
        model = item.model
        if model is None:
            raise RuntimeError("parse drop이 없는 model delta가 비어 있습니다")
        target = getattr(model, "target_ordinal", None)
        if target is not None and target_counts[target] > 1:
            drops.append(DroppedDelta(item.output_ordinal, DropReason.DUPLICATE_TARGET, item.raw))
            continue
        try:
            delta, weight = _resolve_delta(
                item.output_ordinal,
                model,
                heads,
                lines,
                tokenizer,
                policy,
            )
        except _InvalidDeltaError as error:
            drops.append(DroppedDelta(item.output_ordinal, error.reason, item.raw))
            continue
        if semantic_units + weight > policy.max_deltas:
            drops.append(
                DroppedDelta(item.output_ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw)
            )
            unit_limit_drop = True
            continue
        accepted.append(delta)
        semantic_units += weight

    return ClassificationResult(
        raw_delta_count=len(raw_deltas),
        deltas=tuple(accepted),
        drops=tuple(drops),
        line_map=context.line_map,
        shortlist=shortlist.items,
        partial_invalid=bool(drops),
        semantic_unit_count=semantic_units,
        raw_delta_saturated=len(raw_deltas) == policy.max_deltas,
        semantic_unit_saturated=semantic_units == policy.max_deltas or unit_limit_drop,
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


def _resolve_delta(
    output_ordinal: int,
    model: ModelDelta,
    heads: dict[int, CandidateHead],
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ResolvedDelta, int]:
    if isinstance(model, ModelCreateDelta):
        evidence, anchors = _resolve_provenance(model.evidence, model.context_anchors, lines)
        return (
            CreateDelta(
                output_ordinal,
                CandidateKind(model.result_kind),
                _content(model.content, tokenizer, policy),
                evidence,
                anchors,
            ),
            1,
        )

    head = _target(model.target_ordinal, model.expected_target_revision, heads)
    if isinstance(model, ModelResolveDelta):
        if head.kind is not CandidateKind.QUESTION:
            raise _InvalidDeltaError(DropReason.INVALID_TARGET_KIND)
        results = _resolve_results(model, lines, tokenizer, policy)
        return (
            ResolveDelta(
                output_ordinal,
                head.candidate_id,
                model.expected_target_revision,
                results,
            ),
            len(results),
        )

    evidence, anchors = _resolve_provenance(model.evidence, model.context_anchors, lines)
    common = (
        output_ordinal,
        head.candidate_id,
        model.expected_target_revision,
    )
    if isinstance(model, ModelAmendDelta):
        content = _changed_content(model.content, head, tokenizer, policy)
        return AmendDelta(*common, content, evidence, anchors), 1
    if isinstance(model, ModelCorrectDelta):
        content = _changed_content(model.content, head, tokenizer, policy)
        return CorrectDelta(*common, content, evidence, anchors), 1
    if isinstance(model, ModelRetractDelta):
        return RetractDelta(*common, evidence, anchors), 1
    if isinstance(model, ModelReaffirmDelta):
        return ReaffirmDelta(*common, evidence, anchors), 1
    raise AssertionError("지원하지 않는 model delta입니다")


def _target(
    ordinal: int,
    expected_revision: int,
    heads: dict[int, CandidateHead],
) -> CandidateHead:
    head = heads.get(ordinal)
    if head is None:
        raise _InvalidDeltaError(DropReason.UNKNOWN_ORDINAL)
    if head.status is CandidateStatus.CLOSED:
        raise _InvalidDeltaError(DropReason.CLOSED_TARGET)
    if expected_revision != head.revision:
        raise _InvalidDeltaError(DropReason.INVALID_TARGET_REVISION)
    return head


def _resolve_results(
    model: ModelResolveDelta,
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ResolveResult, ...]:
    resolved: list[ResolveResult] = []
    identities: set[tuple[CandidateKind, str]] = set()
    for result_ordinal, item in enumerate(model.results):
        kind = CandidateKind(item.result_kind)
        content = _content(item.content, tokenizer, policy)
        identity = (kind, content)
        if identity in identities:
            raise _InvalidDeltaError(DropReason.OPERATION_INVARIANT)
        identities.add(identity)
        evidence, anchors = _resolve_provenance(item.evidence, item.context_anchors, lines)
        resolved.append(ResolveResult(result_ordinal, kind, content, evidence, anchors))
    return tuple(resolved)


def _resolve_provenance(
    evidence: Sequence[ModelEvidence],
    context_anchors: Sequence[int],
    lines: Mapping[int, RenderedLine],
) -> tuple[tuple[ResolvedEvidence, ...], tuple[RenderedLine, ...]]:
    resolved_evidence: list[ResolvedEvidence] = []
    for item in evidence:
        line = _line(lines, item.line)
        role = EvidenceRole(item.role)
        if role is not EvidenceRole.REFERENCES and line.source is not LineSource.BATCH:
            raise _InvalidDeltaError(DropReason.INVALID_LINE_SOURCE)
        resolved_evidence.append(ResolvedEvidence(role, line))
    anchors = tuple(_line(lines, number) for number in context_anchors)
    if any(line.source is not LineSource.WINDOW for line in anchors):
        raise _InvalidDeltaError(DropReason.INVALID_LINE_SOURCE)
    return tuple(resolved_evidence), anchors


def _line(lines: Mapping[int, RenderedLine], number: int) -> RenderedLine:
    line = lines.get(number)
    if line is None:
        raise _InvalidDeltaError(DropReason.UNKNOWN_LINE)
    return line


def _content(value: str, tokenizer: TokenCodec, policy: ClassificationPolicy) -> str:
    content = normalize("NFC", value)
    if (
        not content
        or len(content) > policy.max_candidate_codepoints
        or tokenizer.size_of(content) > policy.max_candidate_tokens
    ):
        raise _InvalidDeltaError(DropReason.OPERATION_INVARIANT)
    return content


def _changed_content(
    value: str,
    head: CandidateHead,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> str:
    content = _content(value, tokenizer, policy)
    if content == normalize("NFC", head.content):
        raise _InvalidDeltaError(DropReason.OPERATION_INVARIANT)
    return content

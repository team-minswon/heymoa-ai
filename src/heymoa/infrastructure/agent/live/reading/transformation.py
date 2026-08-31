from collections.abc import Mapping

from heymoa.application.dto.live_context import (
    AmendDelta,
    CandidateHead,
    CorrectDelta,
    CreateDelta,
    ReaffirmDelta,
    RenderedLine,
    ResolvedDelta,
    ResolveDelta,
    ResolveResult,
    RetractDelta,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import CandidateKind, DropReason
from heymoa.infrastructure.agent.live.contract.wire import AmendDelta as ModelAmendDelta
from heymoa.infrastructure.agent.live.contract.wire import CorrectDelta as ModelCorrectDelta
from heymoa.infrastructure.agent.live.contract.wire import CreateDelta as ModelCreateDelta
from heymoa.infrastructure.agent.live.contract.wire import ModelDelta
from heymoa.infrastructure.agent.live.contract.wire import ReaffirmDelta as ModelReaffirmDelta
from heymoa.infrastructure.agent.live.contract.wire import ResolveDelta as ModelResolveDelta
from heymoa.infrastructure.agent.live.contract.wire import RetractDelta as ModelRetractDelta
from heymoa.infrastructure.agent.live.reading.validation import (
    InvalidDeltaError,
    resolve_provenance,
    resolve_target,
    validate_changed_content,
    validate_content,
    validate_roles,
)


def resolve_delta(
    output_ordinal: int,
    model: ModelDelta,
    heads: dict[int, CandidateHead],
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ResolvedDelta, int]:
    if isinstance(model, ModelCreateDelta):
        return _resolve_create(output_ordinal, model, lines, tokenizer, policy), 1
    head = resolve_target(model.target_ordinal, model.expected_target_revision, heads)
    if isinstance(model, ModelResolveDelta):
        return _resolve_question(output_ordinal, model, head, lines, tokenizer, policy)
    return _resolve_target_change(output_ordinal, model, head, lines, tokenizer, policy), 1


def _resolve_create(
    output_ordinal: int,
    model: ModelCreateDelta,
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> CreateDelta:
    evidence, anchors = resolve_provenance(model.evidence, model.context_anchors, lines)
    validate_roles(model.operation, model.evidence)
    return CreateDelta(
        output_ordinal,
        CandidateKind(model.result_kind),
        validate_content(model.content, tokenizer, policy),
        evidence,
        anchors,
    )


def _resolve_question(
    output_ordinal: int,
    model: ModelResolveDelta,
    head: CandidateHead,
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[ResolveDelta, int]:
    if head.kind is not CandidateKind.QUESTION:
        raise InvalidDeltaError(DropReason.INVALID_TARGET_KIND)
    results = _resolve_results(model, lines, tokenizer, policy)
    delta = ResolveDelta(output_ordinal, head.candidate_id, model.expected_target_revision, results)
    return delta, len(results)


def _resolve_target_change(
    output_ordinal: int,
    model: ModelAmendDelta | ModelCorrectDelta | ModelRetractDelta | ModelReaffirmDelta,
    head: CandidateHead,
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ResolvedDelta:
    evidence, anchors = resolve_provenance(model.evidence, model.context_anchors, lines)
    validate_roles(model.operation, model.evidence)
    common = (output_ordinal, head.candidate_id, model.expected_target_revision)
    if isinstance(model, ModelAmendDelta):
        content = validate_changed_content(model.content, head, tokenizer, policy)
        return AmendDelta(*common, content, evidence, anchors)
    if isinstance(model, ModelCorrectDelta):
        content = validate_changed_content(model.content, head, tokenizer, policy)
        return CorrectDelta(*common, content, evidence, anchors)
    if isinstance(model, ModelRetractDelta):
        return RetractDelta(*common, evidence, anchors)
    if isinstance(model, ModelReaffirmDelta):
        return ReaffirmDelta(*common, evidence, anchors)
    raise AssertionError("지원하지 않는 model delta입니다")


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
        content = validate_content(item.content, tokenizer, policy)
        identity = (kind, content)
        if identity in identities:
            raise InvalidDeltaError(DropReason.OPERATION_INVARIANT)
        identities.add(identity)
        evidence, anchors = resolve_provenance(item.evidence, item.context_anchors, lines)
        validate_roles(model.operation, item.evidence)
        resolved.append(ResolveResult(result_ordinal, kind, content, evidence, anchors))
    return tuple(resolved)

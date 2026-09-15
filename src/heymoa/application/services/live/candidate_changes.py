"""Candidate draft와 transition을 기존 원장 변경으로 compile합니다."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import (
    Change,
    ChangeResult,
    Citation,
    CitedLine,
    DraftUnit,
    Dropped,
    ModelInput,
    Proposal,
    SemanticTransition,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.interpretation import (
    cite_lines,
    cite_references,
    target_proposal,
    validate_content,
)
from heymoa.domain.exceptions import InvalidChangeError
from heymoa.domain.value_objects.change import (
    MAX_CITATIONS,
    MAX_RESOLVE_RESULTS,
    CitationRole,
    DropReason,
    Operation,
)
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["CandidateCompilation", "compile_candidate_changes"]


@dataclass(frozen=True, slots=True)
class CandidateCompilation:
    changes: tuple[Change, ...]
    drops: tuple[Dropped, ...]
    semantic_units: int
    unit_limit_drop: bool


@dataclass(frozen=True, slots=True)
class _Transition:
    value: SemanticTransition
    raw: JsonValue


def compile_candidate_changes(
    model_input: ModelInput,
    drafts: Sequence[DraftUnit],
    transitions: Sequence[tuple[SemanticTransition, JsonValue]],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> CandidateCompilation:
    """Action group 하나를 전부 검증한 뒤 독립 group별로 변경을 남깁니다."""
    draft_by_ordinal = {draft.ordinal: draft for draft in drafts}
    groups = _groups(transitions)
    invalid_groups = _groups_with_duplicate_targets(groups)
    changes: list[Change] = []
    drops: list[Dropped] = []
    used = 0
    limit_hit = False
    for group, items in groups.items():
        try:
            if group in invalid_groups:
                raise InvalidChangeError(DropReason.DUPLICATE_TARGET)
            compiled = _compile_group(model_input, draft_by_ordinal, items, tokenizer, policy)
            weight = sum(len(change.results) or 1 for change in compiled)
            if used + weight > policy.max_deltas:
                limit_hit = True
                raise InvalidChangeError(DropReason.SEMANTIC_UNIT_LIMIT)
        except InvalidChangeError as error:
            drops.extend(
                Dropped(item.value.result, error.reason, item.raw, item.value.target)
                for item in items
            )
            continue
        changes.extend(compiled)
        used += weight
    changes.sort(key=lambda item: item.output_ordinal)
    drops.sort(key=lambda item: item.output_ordinal)
    return CandidateCompilation(tuple(changes), tuple(drops), used, limit_hit)


def _groups(
    transitions: Sequence[tuple[SemanticTransition, JsonValue]],
) -> dict[int, list[_Transition]]:
    groups: dict[int, list[_Transition]] = {}
    for transition, raw in transitions:
        groups.setdefault(transition.group, []).append(_Transition(transition, raw))
    return groups


def _groups_with_duplicate_targets(groups: dict[int, list[_Transition]]) -> set[int]:
    target_groups: dict[int, set[int]] = {}
    invalid: set[int] = set()
    for group, items in groups.items():
        non_resolve = [
            item.value.target for item in items if item.value.operation is not Operation.RESOLVE
        ]
        duplicates = {
            target for target, count in Counter(non_resolve).items() if target and count > 1
        }
        if duplicates:
            invalid.add(group)
        for target in {item.value.target for item in items if item.value.target is not None}:
            target_groups.setdefault(target, set()).add(group)
    for owners in target_groups.values():
        if len(owners) > 1:
            invalid.update(owners)
    return invalid


def _compile_group(
    model_input: ModelInput,
    drafts: dict[int, DraftUnit],
    items: list[_Transition],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[Change, ...]:
    operations = {item.value.operation for item in items}
    if Operation.RESOLVE in operations:
        if operations != {Operation.RESOLVE}:
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
        return (_resolve_group(model_input, drafts, items, tokenizer, policy),)
    return tuple(_compile_one(model_input, drafts, item.value, tokenizer, policy) for item in items)


def _compile_one(
    model_input: ModelInput,
    drafts: dict[int, DraftUnit],
    transition: SemanticTransition,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    result = _result_draft(drafts, transition)
    citations = _citations(model_input, drafts, transition)
    if transition.operation is Operation.CREATE:
        content = validate_content(result.content or "", tokenizer, policy)
        return _checked(
            Change(transition.result, Operation.CREATE, None, result.kind, content, citations)
        )

    target = _target(model_input, transition)
    if result.kind is not target.kind:
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    if transition.operation is Operation.RETRACT:
        return _checked(Change(transition.result, Operation.RETRACT, target, None, None, citations))
    if transition.operation is Operation.REAFFIRM:
        if result.content != target.content:
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
        return _checked(
            Change(transition.result, Operation.REAFFIRM, target, None, None, citations)
        )
    content = validate_content(result.content or "", tokenizer, policy, unchanged_from=target)
    return _checked(
        Change(transition.result, transition.operation, target, None, content, citations)
    )


def _resolve_group(
    model_input: ModelInput,
    drafts: dict[int, DraftUnit],
    items: list[_Transition],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    first = items[0].value
    target = _target(model_input, first)
    if target.kind is not ProposalKind.QUESTION or len(items) > MAX_RESOLVE_RESULTS:
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    if any(
        (item.value.target, item.value.expected_target_revision)
        != (first.target, first.expected_target_revision)
        for item in items
    ):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    results: list[ChangeResult] = []
    for item in items:
        result = _result_draft(drafts, item.value)
        citations = _citations(model_input, drafts, item.value)
        content = validate_content(result.content or "", tokenizer, policy)
        if result.kind is None or not Operation.RESOLVE.accepts_citations(
            [c.role for c in citations]
        ):
            raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
        results.append(ChangeResult(item.value.result, result.kind, content, citations))
    if len({(result.kind, result.content) for result in results}) != len(results):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return Change(first.result, Operation.RESOLVE, target, None, None, (), tuple(results))


def _result_draft(drafts: dict[int, DraftUnit], transition: SemanticTransition) -> DraftUnit:
    result = drafts.get(transition.result)
    if result is None or result.content is None or result.kind is None:
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    for ordinal in transition.drafts:
        draft = drafts.get(ordinal)
        if draft is None or (draft.kind, draft.content, draft.qualifier) != (
            result.kind,
            result.content,
            result.qualifier,
        ):
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return result


def _target(model_input: ModelInput, transition: SemanticTransition) -> Proposal:
    if transition.target is None or transition.expected_target_revision is None:
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    target = target_proposal(model_input, transition.target).proposal
    if target.revision != transition.expected_target_revision:
        raise InvalidChangeError(DropReason.INVALID_TARGET_REVISION)
    return target


def _citations(
    model_input: ModelInput, drafts: dict[int, DraftUnit], transition: SemanticTransition
) -> tuple[Citation, ...]:
    citations: dict[tuple[object, CitationRole], Citation] = {}
    for ordinal in transition.drafts:
        draft = drafts.get(ordinal)
        if draft is None:
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
        evidence = cite_lines(
            model_input, tuple(CitedLine(line, role) for line, role in draft.evidence)
        )
        references = cite_references(model_input, draft.references)
        for citation in (*evidence, *references):
            citations.setdefault((citation.utterance.segment_id, citation.role), citation)
    if not 1 <= len(citations) <= MAX_CITATIONS:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    return tuple(citations.values())


def _checked(change: Change) -> Change:
    if not change.operation.accepts_citations([citation.role for citation in change.citations]):
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    return change

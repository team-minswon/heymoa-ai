"""모델이 낸 명제를 기존 명제와 비교해 원장 변경으로 만듭니다.

    기존 없음                         → CREATE
    기존 없음 + 답함                   → RESOLVE (같은 질문의 답들을 한 변경으로 묶음)
    기존 + 닫힘                       → RETRACT
    기존 + 내용 없음                   → REAFFIRM
    기존 + 내용, 근거에 REFUTES 없음   → AMEND
    기존 + 내용, 근거에 REFUTES 있음   → CORRECT

CORRECT 는 SUPPORTS 도 있어야 하는데 모델에게 두 번 묻지 않습니다. 옛 내용을 뒤집는 그
발화가 새 내용의 근거이므로 첫 REFUTES 와 같은 줄로 파생합니다.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.change import Change, ChangeResult, Dropped
from heymoa.application.dto.live.citation import Citation
from heymoa.application.dto.live.model_input import ModelInput
from heymoa.application.dto.live.proposal_output import ProposalOutput
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.interpretation import (
    cite_lines,
    target_proposal,
    validate_content,
)
from heymoa.domain.exceptions import InvalidChangeError
from heymoa.domain.value_objects.change import MAX_CITATIONS, CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["Derivation", "derive_changes"]


@dataclass(frozen=True, slots=True)
class Derivation:
    changes: tuple[Change, ...]
    drops: tuple[Dropped, ...]
    semantic_units: int
    """받아들인 변경의 의미 단위 수입니다. RESOLVE 는 답 하나마다 하나입니다."""
    unit_limit_drop: bool


@dataclass(frozen=True, slots=True)
class _Output:
    ordinal: int
    value: ProposalOutput
    raw: JsonValue


def derive_changes(
    model_input: ModelInput,
    outputs: Sequence[tuple[ProposalOutput, JsonValue]],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Derivation:
    items = [_Output(index, value, raw) for index, (value, raw) in enumerate(outputs)]
    target_counts = Counter(item.value.existing for item in items if item.value.existing)
    changes: list[Change] = []
    drops: list[Dropped] = []
    resolves: dict[str, Change] = {}
    units = 0
    unit_limit_drop = False
    for item in items:
        try:
            change = _derive_change(model_input, item, target_counts, tokenizer, policy)
            merged_into = _same_question(resolves, change)
        except InvalidChangeError as error:
            drops.append(Dropped(item.ordinal, error.reason, item.raw))
            continue
        weight = max(1, len(change.results))
        if units + weight > policy.max_deltas:
            drops.append(Dropped(item.ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw))
            unit_limit_drop = True
            continue
        units += weight
        if merged_into is None:
            changes.append(change)
            if change.operation is Operation.RESOLVE and change.target is not None:
                resolves[str(change.target.id)] = change
            continue
        merged = _merge_resolve(merged_into, change)
        changes[changes.index(merged_into)] = merged
        resolves[str(merged.target.id)] = merged  # type: ignore[union-attr]
    return Derivation(tuple(changes), tuple(drops), units, unit_limit_drop)


def _derive_change(
    model_input: ModelInput,
    item: _Output,
    target_counts: Counter[int],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    output = item.value
    citations = cite_lines(model_input, output.citations)
    if output.existing is None:
        if output.answers is None:
            return _create_change(item, citations, tokenizer, policy)
        return _resolve_change(model_input, item, citations, tokenizer, policy)
    if target_counts[output.existing] > 1:
        raise InvalidChangeError(DropReason.DUPLICATE_TARGET)
    target = target_proposal(model_input, output.existing).proposal
    if output.closed:
        return _check_citations(
            Change(item.ordinal, Operation.RETRACT, target, None, None, citations)
        )
    if output.content is None:
        return _check_citations(
            Change(item.ordinal, Operation.REAFFIRM, target, None, None, citations)
        )
    content = validate_content(output.content, tokenizer, policy, unchanged_from=target)
    if any(entry.role is CitationRole.REFUTES for entry in citations):
        citations = _with_supports(citations)
        return _check_citations(
            Change(item.ordinal, Operation.CORRECT, target, None, content, citations)
        )
    return _check_citations(Change(item.ordinal, Operation.AMEND, target, None, content, citations))


def _create_change(
    item: _Output,
    citations: tuple[Citation, ...],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    content = validate_content(item.value.content or "", tokenizer, policy)
    return _check_citations(
        Change(item.ordinal, Operation.CREATE, None, item.value.kind, content, citations)
    )


def _resolve_change(
    model_input: ModelInput,
    item: _Output,
    citations: tuple[Citation, ...],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    output = item.value
    question = target_proposal(model_input, output.answers or 0).proposal
    if question.kind is not ProposalKind.QUESTION or output.kind in (None, ProposalKind.QUESTION):
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    assert output.kind is not None  # noqa: S101 — 바로 위에서 걸렀습니다
    content = validate_content(output.content or "", tokenizer, policy)
    if not Operation.RESOLVE.accepts_citations([c.role for c in citations]):
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    result = ChangeResult(0, output.kind, content, citations)
    return Change(item.ordinal, Operation.RESOLVE, question, None, None, (), (result,))


def _same_question(resolves: dict[str, Change], change: Change) -> Change | None:
    """이미 같은 질문을 답하는 변경이 있으면 그것입니다. 같은 답이 두 번이면 버립니다."""
    if change.operation is not Operation.RESOLVE or change.target is None:
        return None
    existing = resolves.get(str(change.target.id))
    if existing is None:
        return None
    result = change.results[0]
    if any((r.kind, r.content) == (result.kind, result.content) for r in existing.results):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return existing


def _merge_resolve(existing: Change, change: Change) -> Change:
    """같은 질문을 답하는 명제들은 한 변경입니다. 질문 닫기가 apply 단위로 원자적이어야 합니다."""
    result = change.results[0]
    appended = ChangeResult(len(existing.results), result.kind, result.content, result.citations)
    return Change(
        existing.output_ordinal,
        Operation.RESOLVE,
        existing.target,
        None,
        None,
        (),
        (*existing.results, appended),
    )


def _with_supports(citations: tuple[Citation, ...]) -> tuple[Citation, ...]:
    if any(c.role is CitationRole.SUPPORTS for c in citations) or len(citations) >= MAX_CITATIONS:
        return citations
    refutes = next(c for c in citations if c.role is CitationRole.REFUTES)
    return (*citations, Citation(refutes.utterance, CitationRole.SUPPORTS))


def _check_citations(change: Change) -> Change:
    roles = [c.role for c in change.citations]
    if not change.operation.accepts_citations(roles) or not 1 <= len(roles) <= MAX_CITATIONS:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    return change

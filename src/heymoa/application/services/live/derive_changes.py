"""모델이 낸 명제를 기존 명제와 비교해 원장 변경으로 만듭니다.

    기존 없음                         → CREATE
    답함                              → RESOLVE (같은 질문의 답들을 한 변경으로, 원자적으로)
    기존 + 닫힘                       → RETRACT
    기존 + 내용 없음                   → REAFFIRM
    기존 + 내용, 근거에 REFUTES 없음   → AMEND
    기존 + 내용, 근거에 REFUTES 있음   → CORRECT

CORRECT 는 SUPPORTS 도 있어야 하는데 모델에게 두 번 묻지 않습니다. 옛 내용을 뒤집는 그
발화가 새 내용의 근거이므로 첫 REFUTES 와 같은 줄로 파생합니다.

250줄을 넘지만 안 쪼갭니다. 대상 중복·답 묶음의 원자성·의미 단위 예산이 한 루프에서 맞물려
있어 갈라 두면 두 파일을 같이 읽어야 합니다.
"""

from __future__ import annotations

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
from heymoa.domain.value_objects.change import (
    MAX_CITATIONS,
    MAX_RESOLVE_RESULTS,
    CitationRole,
    DropReason,
    Operation,
)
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
    """모델 출력을 원장 변경으로 파생합니다.

    Args:
        outputs: 모델이 낸 명제와 그 원문. 원문은 버릴 때 그대로 남깁니다.

    Returns:
        받아들인 변경과 버린 항목. 같은 질문의 답들은 RESOLVE 하나로 묶이고, 그중 하나라도
        못 받아들이면 **그 질문의 답 전부를 버립니다** — 일부 답만으로 질문을 닫으면 나머지
        답을 다음 주기에 되살릴 길이 없습니다.
    """
    items = [_Output(index, value, raw) for index, (value, raw) in enumerate(outputs)]
    targets = _Targets.of(items)
    groups = _group_answers(items)
    changes: list[Change] = []
    drops: list[Dropped] = []
    budget = _UnitBudget(policy.max_deltas)
    handled: set[int] = set()
    for item in items:
        number = item.value.answers
        if number is None:
            _admit_update(model_input, item, targets, tokenizer, policy, budget, changes, drops)
        elif number not in handled:
            handled.add(number)
            _admit_answers(
                model_input, groups[number], targets, tokenizer, policy, budget, changes, drops
            )
    changes.sort(key=lambda change: change.output_ordinal)
    drops.sort(key=lambda dropped: dropped.output_ordinal)
    return Derivation(tuple(changes), tuple(drops), budget.used, budget.limit_hit)


def _admit_update(
    model_input: ModelInput,
    item: _Output,
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    budget: _UnitBudget,
    changes: list[Change],
    drops: list[Dropped],
) -> None:
    try:
        change = _derive_change(model_input, item, targets, tokenizer, policy)
    except InvalidChangeError as error:
        drops.append(Dropped(item.ordinal, error.reason, item.raw))
        return
    if not budget.admit(1):
        drops.append(Dropped(item.ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw))
        return
    changes.append(change)


def _admit_answers(
    model_input: ModelInput,
    group: Sequence[_Output],
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    budget: _UnitBudget,
    changes: list[Change],
    drops: list[Dropped],
) -> None:
    """답 묶음은 통째로 받거나 통째로 버립니다. 예산도 묶음 단위로 잽니다."""
    try:
        change = _resolve_change(model_input, group, targets, tokenizer, policy)
    except InvalidChangeError as error:
        drops.extend(Dropped(item.ordinal, error.reason, item.raw) for item in group)
        return
    if not budget.admit(len(change.results)):
        drops.extend(
            Dropped(item.ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw) for item in group
        )
        return
    changes.append(change)


@dataclass(frozen=True, slots=True)
class _Targets:
    """출력들이 어느 명제를 몇 번 겨냥했나. 같은 명제를 두 변경이 겨냥하면 서버가 전체를 거절합니다."""

    updated: Counter[int]
    answered: frozenset[int]

    @classmethod
    def of(cls, items: Sequence[_Output]) -> _Targets:
        return cls(
            Counter(item.value.existing for item in items if item.value.existing is not None),
            frozenset(item.value.answers for item in items if item.value.answers is not None),
        )

    def is_duplicated(self, number: int) -> bool:
        return self.updated[number] > 1 or (self.updated[number] >= 1 and number in self.answered)


@dataclass(slots=True)
class _UnitBudget:
    """받아들인 변경의 의미 단위 예산입니다. RESOLVE 는 답 하나마다 하나를 씁니다."""

    limit: int
    used: int = 0
    limit_hit: bool = False

    def admit(self, weight: int) -> bool:
        if self.used + weight > self.limit:
            self.limit_hit = True
            return False
        self.used += weight
        return True


def _group_answers(items: Sequence[_Output]) -> dict[int, list[_Output]]:
    """같은 질문을 답하는 출력들을 질문 번호로 묶습니다."""
    groups: dict[int, list[_Output]] = {}
    for item in items:
        if item.value.answers is not None:
            groups.setdefault(item.value.answers, []).append(item)
    return groups


def _derive_change(
    model_input: ModelInput,
    item: _Output,
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    output = item.value
    citations = cite_lines(model_input, output.citations)
    if output.existing is None:
        return _create_change(item, citations, tokenizer, policy)
    if targets.is_duplicated(output.existing):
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
    group: Sequence[_Output],
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    """같은 질문의 답들을 RESOLVE 하나로 만듭니다. 하나라도 어긋나면 전부 버립니다."""
    first = group[0]
    number = first.value.answers or 0
    question = target_proposal(model_input, number).proposal
    if question.kind is not ProposalKind.QUESTION:
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    if targets.updated[number] >= 1:
        raise InvalidChangeError(DropReason.DUPLICATE_TARGET)
    if len(group) > MAX_RESOLVE_RESULTS:
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    results: list[ChangeResult] = []
    for item in group:
        result = _answer(model_input, item, len(results), tokenizer, policy)
        if any((r.kind, r.content) == (result.kind, result.content) for r in results):
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
        results.append(result)
    return Change(first.ordinal, Operation.RESOLVE, question, None, None, (), tuple(results))


def _answer(
    model_input: ModelInput,
    item: _Output,
    ordinal: int,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ChangeResult:
    output = item.value
    if output.kind in (None, ProposalKind.QUESTION):
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    citations = cite_lines(model_input, output.citations)
    if not Operation.RESOLVE.accepts_citations([c.role for c in citations]):
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    if not 1 <= len(citations) <= MAX_CITATIONS:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    content = validate_content(output.content or "", tokenizer, policy)
    return ChangeResult(ordinal, output.kind, content, citations)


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

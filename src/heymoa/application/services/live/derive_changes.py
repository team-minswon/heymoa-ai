"""모델이 낸 명제를 기존 명제와 비교해 원장 변경으로 만듭니다.

    기존 없음                         → CREATE
    답함                              → RESOLVE (같은 질문의 답들을 한 변경으로, 원자적으로)
    기존 + 닫힘                       → RETRACT
    기존 + 내용 없음                   → REAFFIRM
    기존 + 내용, 근거에 REFUTES 없음   → AMEND
    기존 + 내용, 근거에 REFUTES 있음   → CORRECT

인용은 배치의 근거(`evidence`)와 앞 맥락의 참조(`references`)를 합친 것입니다. 합계가
`MAX_CITATIONS` 를 넘으면 참조를 뒤에서부터 자릅니다 — 근거보다 참조가 약하고, 참조 하나
때문에 명제를 버리는 것이 손해입니다. 잘린 수는 `Derivation` 에 남깁니다.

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

__all__ = ["Derivation", "derive_changes"]


@dataclass(frozen=True, slots=True)
class Derivation:
    changes: tuple[Change, ...]
    drops: tuple[Dropped, ...]
    semantic_units: int
    """받아들인 변경의 의미 단위 수입니다. RESOLVE 는 답 하나마다 하나입니다."""
    unit_limit_drop: bool
    trimmed_references: int = 0
    """인용 합계 상한 때문에 잘라 낸 앞 맥락 참조의 수입니다."""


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
    citing = _Citing(model_input)
    handled: set[int] = set()
    for item in items:
        number = item.value.answers
        if number is None:
            _admit_update(citing, item, targets, tokenizer, policy, budget, changes, drops)
        elif number not in handled:
            handled.add(number)
            _admit_answers(
                citing, groups[number], targets, tokenizer, policy, budget, changes, drops
            )
    changes.sort(key=lambda change: change.output_ordinal)
    drops.sort(key=lambda dropped: dropped.output_ordinal)
    return Derivation(
        tuple(changes), tuple(drops), budget.used, budget.limit_hit, citing.trimmed_references
    )


def _admit_update(
    citing: _Citing,
    item: _Output,
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    budget: _UnitBudget,
    changes: list[Change],
    drops: list[Dropped],
) -> None:
    try:
        change = _derive_change(citing, item, targets, tokenizer, policy)
    except InvalidChangeError as error:
        drops.append(Dropped(item.ordinal, error.reason, item.raw, item.value.existing))
        return
    if not budget.admit(1):
        drops.append(
            Dropped(item.ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw, item.value.existing)
        )
        return
    changes.append(change)


def _admit_answers(
    citing: _Citing,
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
        change = _resolve_change(citing, group, targets, tokenizer, policy)
    except InvalidChangeError as error:
        drops.extend(
            Dropped(item.ordinal, error.reason, item.raw, item.value.existing) for item in group
        )
        return
    if not budget.admit(len(change.results)):
        drops.extend(
            Dropped(item.ordinal, DropReason.SEMANTIC_UNIT_LIMIT, item.raw, item.value.existing)
            for item in group
        )
        return
    changes.append(change)


@dataclass(slots=True)
class _Citing:
    """모델 출력의 번호를 인용으로 되돌리고, 상한에 잘린 참조를 셉니다."""

    model_input: ModelInput
    trimmed_references: int = 0

    def cite(self, output: ProposalOutput) -> tuple[Citation, ...]:
        evidence = cite_lines(self.model_input, output.citations)
        references = cite_references(self.model_input, output.references)
        room = max(0, MAX_CITATIONS - len(evidence))
        self.trimmed_references += max(0, len(references) - room)
        return (*evidence, *references[:room])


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
    citing: _Citing,
    item: _Output,
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    model_input = citing.model_input
    output = item.value
    citations = citing.cite(output)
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
    _require_agenda_window(item.value.kind, citations, policy)
    content = validate_content(item.value.content or "", tokenizer, policy)
    return _check_citations(
        Change(item.ordinal, Operation.CREATE, None, item.value.kind, content, citations)
    )


def _require_agenda_window(
    kind: ProposalKind | None, citations: tuple[Citation, ...], policy: ClassificationPolicy
) -> None:
    """안건은 회의 시작에 선언되는 틀입니다. 앞부분 밖의 근거로 만든 AGENDA 는 내용을 틀로 착각한 것입니다."""
    if kind is ProposalKind.AGENDA and any(
        c.utterance.sequence > policy.agenda_window_utterances for c in citations
    ):
        raise InvalidChangeError(DropReason.AGENDA_OUT_OF_WINDOW)


def _resolve_change(
    citing: _Citing,
    group: Sequence[_Output],
    targets: _Targets,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> Change:
    """같은 질문의 답들을 RESOLVE 하나로 만듭니다. 하나라도 어긋나면 전부 버립니다."""
    first = group[0]
    number = first.value.answers or 0
    question = target_proposal(citing.model_input, number).proposal
    if question.kind is not ProposalKind.QUESTION:
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    if targets.updated[number] >= 1:
        raise InvalidChangeError(DropReason.DUPLICATE_TARGET)
    if len(group) > MAX_RESOLVE_RESULTS:
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    results: list[ChangeResult] = []
    for item in group:
        result = _answer(citing, item, len(results), tokenizer, policy)
        if any((r.kind, r.content) == (result.kind, result.content) for r in results):
            raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
        results.append(result)
    return Change(first.ordinal, Operation.RESOLVE, question, None, None, (), tuple(results))


def _answer(
    citing: _Citing,
    item: _Output,
    ordinal: int,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ChangeResult:
    output = item.value
    if output.kind in (None, ProposalKind.QUESTION):
        raise InvalidChangeError(DropReason.INVALID_TARGET_KIND)
    citations = citing.cite(output)
    if not Operation.RESOLVE.accepts_citations([c.role for c in citations]):
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    if not 1 <= len(citations) <= MAX_CITATIONS:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    _require_agenda_window(output.kind, citations, policy)
    content = validate_content(output.content or "", tokenizer, policy)
    return ChangeResult(ordinal, output.kind, content, citations)


def _check_citations(change: Change) -> Change:
    roles = [c.role for c in change.citations]
    if not change.operation.accepts_citations(roles) or not 1 <= len(roles) <= MAX_CITATIONS:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    return change

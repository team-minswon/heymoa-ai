"""실시간 기록 한 줄을 데이터셋 기대값(`expect/`)에 대조합니다.

판정은 통과·위반·미적용 셋이고 **미적용은 통과로 세지 않습니다.** 코드로 볼 수 있는 것만 보고,
나머지는 이유를 달아 미적용으로 남깁니다. 대조 규약은 다음과 같습니다.

- 대응: 기대 CREATE(와 RESOLVE 의 답)마다, 아직 대응하지 않은 산출 명제 중 종류가 같고 필수 인용 쌍을
  모두 가진 것을 고릅니다. 의미 조건까지 채운 것이 있으면 그중 **기록 순서의 첫 산출**, 없으면 첫 후보입니다
- 의미 조건: `must_mention` 은 공백·대소문자를 무시한 **부분 문자열 포함**, `must_not_mention` 은 같은
  방식의 포함으로 근사합니다. 동의 표현을 못 받으므로 이 근거로만 난 위반은 `needs_judge` 로 표시합니다
- 변경: 대응한 명제를 대상으로 한, 앞 사건 뒤의 **첫** 산출 변경과 비교합니다. 연산, 필수 인용 쌍, 기대
  연산이 받는 역할 조합(`Operation.accepts_citations`), 의미 조건을 봅니다
- 한 배치에 합쳐진 변화: 같은 명제의 사건이 한 배치에 여럿이면 시간 순서의 최종 상태 하나로 봅니다. 연산은
  CREATE 가 끼면 CREATE, 아니면 마지막 사건의 것이고, 의미 조건은 마지막 사건의 것, 인용은 역할 없이 sequence 만 봅니다
- 끝 상태: 대응한 명제의 마지막 원장 상태를 종류·열림·닫힌 사유·의미 조건으로 봅니다. 대응이 없으면 사건
  판정이 이미 위반으로 셌으므로 미적용입니다. **원장은 서버 적용 규칙의 근사라**(`benchmarks.live.ledger`)
  통과든 위반이든 `needs_judge` 로 표시해 깨끗한 통과로 세지 않습니다
- forbid: 일반 자연어 규칙은 미적용이고 판정자 몫입니다. `reject_unexpected` 가 동결된 규칙은 기대
  사건에 대응하지 않은 명제나 변경이 하나라도 있으면 위반입니다
- 케이스나 배치가 실패했거나 원장을 기록하지 않은 기록은 전부 미적용입니다

판정 한 줄의 모양은 `benchmarks.grading.rule_checks` 이고 단위는 사건·끝 상태·forbid 구간입니다.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.live.expectations import (
    ExpectedAnswer,
    ExpectedCitation,
    ExpectedEvent,
    ExpectedFinal,
    ForbiddenSpan,
    Mentions,
    SessionExpectation,
)
from benchmarks.live.records import (
    CitationPairs,
    Produced,
    ProducedUnit,
    ProducedUpdate,
    read_produced,
)
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalStatus

__all__ = ["CheckRule", "check_session"]


class CheckRule(StrEnum):
    EVENT = "EVENT"
    """의미 변화 하나입니다. 한 배치에 합쳐진 변화는 하나로 셉니다."""
    FINAL = "FINAL"
    FORBID = "FORBID"


def check_session(expectation: SessionExpectation, row: Row) -> tuple[RuleCheck, ...]:
    """기록 한 줄을 그 세션의 기대값에 대조합니다.

    Returns:
        사건, 끝 상태, forbid 순서의 판정입니다.
    """
    unreadable = _unreadable(row)
    if unreadable is not None:
        forbids = tuple(_unreadable_forbid(span, unreadable) for span in expectation.forbid)
        return (*_build_not_applied(expectation, unreadable), *forbids)
    produced = read_produced(row)
    matcher = _Matcher(produced)
    events = tuple(matcher.check_group(group) for group in _group(expectation.events, produced))
    finals = tuple(matcher.check_final(final) for final in expectation.final)
    forbids = tuple(matcher.check_forbid(span) for span in expectation.forbid)
    return (*events, *finals, *forbids)


def _unreadable_forbid(span: ForbiddenSpan, reason: str) -> RuleCheck:
    return RuleCheck(
        CheckRule.FORBID,
        f"{span.from_sequence}~{span.to_sequence} {span.rule}",
        Verdict.NOT_APPLIED,
        reason,
        False,
    )


def _unreadable(row: Row) -> str | None:
    if not row.get("ok"):
        return "케이스나 배치가 실패해 원장이 이어지지 않았습니다"
    if "ledger" not in row:
        return "원장을 기록하지 않은 기록입니다"
    return None


def _build_not_applied(expectation: SessionExpectation, reason: str) -> Iterable[RuleCheck]:
    for event in expectation.events:
        yield RuleCheck(
            CheckRule.EVENT, _Group((event,)).subject, Verdict.NOT_APPLIED, reason, False
        )
    for final in expectation.final:
        yield RuleCheck(CheckRule.FINAL, _final_subject(final), Verdict.NOT_APPLIED, reason, False)


@dataclass(frozen=True, slots=True)
class _Group:
    """한 배치에 들어온 같은 명제의 사건들입니다. 대부분 하나입니다."""

    events: tuple[ExpectedEvent, ...]

    @property
    def last(self) -> ExpectedEvent:
        return self.events[-1]

    @property
    def operation(self) -> Operation:
        if any(event.operation is Operation.CREATE for event in self.events):
            return Operation.CREATE
        return self.last.operation

    @property
    def subject(self) -> str:
        sequences = "·".join(str(event.at_sequence) for event in self.events)
        return f"{sequences} {self.operation} {self.last.proposal_id}"

    def missing_citations(self, produced: CitationPairs) -> list[str]:
        if len(self.events) == 1:
            return _missing_pairs(self.last.citations, produced)
        cited = {sequence for sequence, _ in produced}
        required = (citation.sequence for event in self.events for citation in event.citations)
        return [str(sequence) for sequence in dict.fromkeys(required) if sequence not in cited]


def _group(events: Sequence[ExpectedEvent], produced: Produced) -> list[_Group]:
    grouped: dict[tuple[str, int], list[ExpectedEvent]] = {}
    for event in events:
        batch = next(
            (
                index
                for index, (first, last) in enumerate(produced.batches)
                if first <= event.at_sequence <= last
            ),
            -1,
        )
        grouped.setdefault((event.proposal_id, batch), []).append(event)
    return [_Group(tuple(each)) for each in grouped.values()]


@dataclass(frozen=True, slots=True)
class _Problem:
    text: str
    semantic: bool = False
    """의미 조건 근사로 난 문제입니다."""


class _Matcher:
    """기대 명제 id 를 산출 명제 id 에 대응시키며 사건을 기대값 순서대로 봅니다."""

    def __init__(self, produced: Produced) -> None:
        self._produced = produced
        self._tracked: dict[str, str] = {}
        self._positions: dict[str, int] = {}
        self._claimed: set[str] = set()
        self._used_updates: set[int] = set()

    def check_group(self, group: _Group) -> RuleCheck:
        if group.operation is Operation.CREATE:
            return _build_check(CheckRule.EVENT, group.subject, self._create_problems(group))
        if group.last.proposal_id not in self._tracked:
            reason = "대상 명제에 대응한 산출이 없어 따라가지 못합니다"
            return RuleCheck(CheckRule.EVENT, group.subject, Verdict.NOT_APPLIED, reason, False)
        return _build_check(CheckRule.EVENT, group.subject, self._update_problems(group))

    def check_final(self, final: ExpectedFinal) -> RuleCheck:
        produced = self._tracked.get(final.proposal_id)
        head = self._produced.final.get(produced) if produced is not None else None
        if head is None:
            reason = "대응한 산출 명제가 없어 따라가지 못합니다"
            return RuleCheck(
                CheckRule.FINAL, _final_subject(final), Verdict.NOT_APPLIED, reason, False
            )
        problems = []
        if head["kind"] != final.kind:
            problems.append(_Problem(f"종류가 {head['kind']} 입니다"))
        status = ProposalStatus.OPEN if head["close_reason"] is None else ProposalStatus.CLOSED
        if status is not final.status or head["close_reason"] != final.close_reason:
            problems.append(_Problem(f"상태가 {status} {head['close_reason']} 입니다"))
        problems += _mention_problems(final, head["content"])
        # 근사 원장에서 읽은 상태라 통과도 판정자 몫으로 둡니다.
        return replace(
            _build_check(CheckRule.FINAL, _final_subject(final), problems), needs_judge=True
        )

    def check_forbid(self, span: ForbiddenSpan) -> RuleCheck:
        subject = f"{span.from_sequence}~{span.to_sequence} {span.rule}"
        if not span.reject_unexpected:
            return RuleCheck(
                CheckRule.FORBID,
                subject,
                Verdict.NOT_APPLIED,
                "자연어 규칙이라 코드로 판정하지 않습니다",
                needs_judge=True,
            )
        units = [
            unit.proposal_id
            for unit in self._produced.units
            if unit.proposal_id not in self._claimed
        ]
        updates = [
            str(update.position)
            for update in self._produced.updates
            if update.position not in self._used_updates
        ]
        extras = [*(f"명제 {unit}" for unit in units), *(f"변경 {update}" for update in updates)]
        if extras:
            return RuleCheck(
                CheckRule.FORBID,
                subject,
                Verdict.VIOLATION,
                f"기대 밖 산출입니다: {', '.join(extras)}",
                False,
            )
        return RuleCheck(CheckRule.FORBID, subject, Verdict.SATISFIED)

    def _create_problems(self, group: _Group) -> list[_Problem]:
        event = group.last
        unit = self._claim(event.proposal_id, event, group.missing_citations, self._produced.units)
        if unit is None:
            return [_Problem("종류와 필수 인용이 맞는 산출 명제가 없습니다")]
        return [
            *_role_problems(Operation.CREATE, unit.citations),
            *_mention_problems(event, unit.content),
        ]

    def _update_problems(self, group: _Group) -> list[_Problem]:
        event = group.last
        produced, after = self._tracked[event.proposal_id], self._positions[event.proposal_id]
        update = next(
            (
                each
                for each in self._produced.updates
                if each.proposal_id == produced and each.position > after
            ),
            None,
        )
        if update is None:
            return [_Problem("대상 명제에 산출 변경이 없습니다")]
        self._positions[event.proposal_id] = update.position
        self._used_updates.add(update.position)
        problems = []
        if update.operation is not group.operation:
            problems.append(
                _Problem(f"연산이 {update.operation} 입니다. 기대는 {group.operation} 입니다")
            )
        missing = group.missing_citations(update.citations)
        problems += [_Problem(f"필수 인용이 없습니다: {each}") for each in missing]
        problems += _role_problems(group.operation, update.citations)
        problems += _mention_problems(event, update.content)
        return problems + self._answer_problems(event, update)

    def _answer_problems(self, event: ExpectedEvent, update: ProducedUpdate) -> list[_Problem]:
        pool = [unit for unit in self._produced.units if unit.proposal_id in update.answers]
        problems = []
        for answer in event.results:
            missing = partial(_missing_pairs, answer.citations)
            unit = self._claim(answer.proposal_id, answer, missing, pool)
            if unit is None:
                problems.append(_Problem(f"답 {answer.proposal_id} 에 맞는 산출 답이 없습니다"))
            else:
                problems += _mention_problems(answer, unit.content)
        return problems

    def _claim(
        self,
        expected_id: str,
        expected: ExpectedEvent | ExpectedAnswer,
        missing: Callable[[CitationPairs], list[str]],
        pool: Iterable[ProducedUnit],
    ) -> ProducedUnit | None:
        """종류와 필수 인용이 맞는 첫 산출을 대응시킵니다. 의미 조건까지 맞는 것을 먼저 고릅니다."""
        candidates = [
            unit
            for unit in pool
            if unit.proposal_id not in self._claimed
            and unit.kind == expected.kind
            and not missing(unit.citations)
        ]
        fitting = (unit for unit in candidates if not _mention_problems(expected, unit.content))
        chosen = next(fitting, candidates[0] if candidates else None)
        if chosen is not None:
            self._claimed.add(chosen.proposal_id)
            self._tracked[expected_id] = chosen.proposal_id
            self._positions[expected_id] = chosen.position
        return chosen


def _missing_pairs(required: Sequence[ExpectedCitation], produced: CitationPairs) -> list[str]:
    return [
        f"{citation.sequence} {citation.role}"
        for citation in required
        if (citation.sequence, citation.role.value) not in produced
    ]


def _role_problems(operation: Operation, citations: CitationPairs) -> list[_Problem]:
    roles = {CitationRole(role) for _, role in citations}
    if operation.accepts_citations(roles):
        return []
    names = "·".join(sorted(roles))
    return [_Problem(f"인용 역할 조합 {names} 을 {operation} 이 받지 않습니다")]


def _mention_problems(mentions: Mentions, content: str) -> list[_Problem]:
    text = _to_comparable(content)
    missing = [phrase for phrase in mentions.must_mention if _to_comparable(phrase) not in text]
    present = [phrase for phrase in mentions.must_not_mention if _to_comparable(phrase) in text]
    return [
        *(_Problem(f"의미 조건 누락: {phrase}", semantic=True) for phrase in missing),
        *(_Problem(f"금지 표현 포함: {phrase}", semantic=True) for phrase in present),
    ]


def _to_comparable(text: str) -> str:
    """공백을 지우고 대소문자를 접은 비교용 문자열입니다."""
    return "".join(text.split()).casefold()


def _build_check(rule: CheckRule, subject: str, problems: Sequence[_Problem]) -> RuleCheck:
    if not problems:
        return RuleCheck(rule, subject, Verdict.SATISFIED, "", False)
    reason = "; ".join(problem.text for problem in problems)
    return RuleCheck(rule, subject, Verdict.VIOLATION, reason, all(p.semantic for p in problems))


def _final_subject(final: ExpectedFinal) -> str:
    return f"끝 {final.proposal_id}"

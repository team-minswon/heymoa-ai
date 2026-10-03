"""프로젝트 개념 요약 기록을 케이스 `expect/` 에 비추는 규칙 층입니다.

기대 키의 뜻은 데이터셋 카드 설명이 정본이고, 모양은 읽을 때 `ProjectSummaryExpectation` 이 확인합니다. 항목은
승인 항목 id 문자열로, 언급은 부분 문자열로 비교합니다. 실패 결과가 기대되면 실패부터 판정하고 요약에 걸린 규칙은
미적용입니다. 의미로 판정할 기대(`forbid`·`task_status`)는 판정자 몫이라 여기서는 미적용으로만 남깁니다.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import Findings, RuleCheck, check_rules, skip_rules
from benchmarks.project.cases import SummaryCase
from benchmarks.project.expectations import ProjectSummaryExpectation
from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto

__all__ = ["check_summary_row"]

type _Json = dict[str, Any]

_SEMANTIC = "의미로 판정할 기대라 판정자에게 맡깁니다"
_NOT_REQUIRED = "기대가 요구하지 않습니다"


@dataclass(frozen=True, slots=True)
class _Run:
    """요약이든 실패든 끝난 줄입니다."""

    summary: _Json | None
    failure: _Json | None
    expectation: ProjectSummaryExpectation
    snapshot: ProjectSnapshotDto


@dataclass(frozen=True, slots=True)
class _Summary:
    statements: tuple[_Json, ...]
    unavailable_reason: str | None
    expectation: ProjectSummaryExpectation
    snapshot: ProjectSnapshotDto

    def approved_sources(self) -> Iterator[_Json]:
        return (
            source
            for statement in self.statements
            for source in statement["sources"]
            if "item" in source
        )

    def sourced_in(self, section: str) -> set[str]:
        return {
            source["item"]["id"]
            for statement in self.statements
            if statement["section"] == section
            for source in statement["sources"]
            if "item" in source
        }

    def text_of(self, section: str | None = None) -> str:
        """섹션 문장의 제목·본문입니다. 섹션을 안 주면 요약 불가 사유까지 본문 전체입니다."""
        parts = [
            f"{statement['title']}\n{statement['explanation']}"
            for statement in self.statements
            if section is None or statement["section"] == section
        ]
        if section is None and self.unavailable_reason:
            parts.append(self.unavailable_reason)
        return "\n".join(parts)


def check_summary_row(row: Row, case: SummaryCase) -> tuple[RuleCheck, ...]:
    """기록 한 줄의 규칙 판정입니다. 요약도 실패 결과도 없이 터진 줄은 모든 규칙이 미적용입니다."""
    summary, failure = row.get("summary"), row.get("failure")
    if summary is None and failure is None:
        return skip_rules((*_RUN_RULES, *_SUMMARY_RULES), f"실행 실패: {row.get('error')}")
    expectation, snapshot = case.expectation, case.inputs.project
    run = check_rules(_RUN_RULES, _Run(summary, failure, expectation, snapshot))
    if summary is None:
        return (*run, *skip_rules(_SUMMARY_RULES, "요약 없이 실패 결과로 끝났습니다"))
    outcome = _Summary(
        tuple(summary["statements"]), summary["unavailable_reason"], expectation, snapshot
    )
    return (*run, *check_rules(_SUMMARY_RULES, outcome))


def _expected_error(run: _Run) -> Findings:
    expected = run.expectation.expected_error
    if run.failure is not None:
        code = run.failure["code"]
        wrong = () if code == expected else (f"기대하지 않은 실패 {code}",)
        return Findings(wrong, 1, "")
    if expected is None:
        return Findings((), 0, "실패를 기대하지 않았습니다")
    return Findings((f"{expected} 대신 요약이 났습니다",), 1, "")


def _summary_absent(run: _Run) -> Findings:
    if not run.expectation.summary_absent:
        return Findings((), 0, _NOT_REQUIRED)
    return Findings(("요약이 있습니다",) if run.summary is not None else (), 1, "")


def _minimum_input_items(run: _Run) -> Findings:
    minimum = run.expectation.minimum_input_items
    if minimum is None:
        return Findings((), 0, _NOT_REQUIRED)
    count = len(run.snapshot.items)
    return Findings(() if count >= minimum else (f"입력 항목 {count}개",), 1, "")


def _semantic(run: _Run) -> Findings:
    return Findings((), 0, _SEMANTIC, needs_judge=True)


def _unavailable(summary: _Summary) -> Findings:
    unavailable = summary.unavailable_reason is not None
    expected = summary.expectation.unavailable
    return Findings(() if unavailable == expected else (f"요약 불가={unavailable}",), 1, "")


def _unavailable_reason(summary: _Summary) -> Findings:
    """안쪽 배열은 대체 표기이고 그중 하나가 사유에 있으면 됩니다."""
    groups = summary.expectation.unavailable_reason_must_mention
    reason = summary.unavailable_reason or ""
    missing = tuple(
        "|".join(group) for group in groups if not any(word in reason for word in group)
    )
    return Findings(missing, len(groups), _NOT_REQUIRED)


def _statement_count(summary: _Summary) -> Findings:
    expected = summary.expectation.statement_count
    if expected is None:
        return Findings((), 0, _NOT_REQUIRED)
    count = len(summary.statements)
    return Findings(() if count == expected else (f"문장 {count}개",), 1, "")


def _must_cover(summary: _Summary) -> Findings:
    wanted = [
        (section, item)
        for section, items in summary.expectation.must_cover.items()
        for item in items
    ]
    missing = tuple(
        f"{section}: {item}" for section, item in wanted if item not in summary.sourced_in(section)
    )
    return Findings(missing, len(wanted), "섹션별 필수 항목이 없습니다")


def _must_not_cover(summary: _Summary) -> Findings:
    banned = [
        (section, item)
        for section, items in summary.expectation.must_not_cover.items()
        for item in items
    ]
    hits = tuple(
        f"{section}: {item}" for section, item in banned if item in summary.sourced_in(section)
    )
    return Findings(hits, len(banned), _NOT_REQUIRED)


def _must_not_source(summary: _Summary) -> Findings:
    banned = summary.expectation.must_not_source
    sourced = {source["item"]["id"] for source in summary.approved_sources()}
    return Findings(tuple(item for item in banned if item in sourced), len(banned), _NOT_REQUIRED)


def _must_mention(summary: _Summary) -> Findings:
    wanted = [
        (section, group)
        for section, groups in summary.expectation.must_mention.items()
        for group in groups
    ]
    missing = tuple(
        f"{section}: {'|'.join(group)}"
        for section, group in wanted
        if not any(word in summary.text_of(section) for word in group)
    )
    return Findings(missing, len(wanted), _NOT_REQUIRED)


def _must_not_mention(summary: _Summary) -> Findings:
    banned = summary.expectation.must_not_mention
    text = summary.text_of()
    return Findings(tuple(word for word in banned if word in text), len(banned), _NOT_REQUIRED)


def _evidence_subset_of_input(summary: _Summary) -> Findings:
    if not summary.expectation.evidence_subset_of_input:
        return Findings((), 0, _NOT_REQUIRED)
    evidence = {str(item.id) for item in summary.snapshot.evidence}
    return _each_source(summary, lambda source: set(source["evidence"]) <= evidence)


def _evidence_subset_of_source_item(summary: _Summary) -> Findings:
    if not summary.expectation.evidence_subset_of_source_item:
        return Findings((), 0, _NOT_REQUIRED)
    items = {str(item.reference.id): item for item in summary.snapshot.items}

    def within_item(source: _Json) -> bool:
        item = items.get(source["item"]["id"])
        return item is not None and set(source["evidence"]) <= {str(each) for each in item.evidence}

    return _each_source(summary, within_item)


def _each_source(summary: _Summary, holds: Callable[[_Json], bool]) -> Findings:
    """승인 출처마다 조건을 봅니다. 승인 출처가 없으면 미적용입니다."""
    sources = list(summary.approved_sources())
    wrong = tuple(source["item"]["id"] for source in sources if not holds(source))
    return Findings(wrong, len(sources), "승인 출처가 없습니다")


def _source_revision_matches_input(summary: _Summary) -> Findings:
    """승인 출처는 입력 항목의 revision, 설명 출처는 입력 설명의 revision 과 같아야 합니다."""
    if not summary.expectation.source_revision_matches_input:
        return Findings((), 0, _NOT_REQUIRED)
    revisions = {str(item.reference.id): item.reference.revision for item in summary.snapshot.items}
    sources = [source for statement in summary.statements for source in statement["sources"]]
    wrong = tuple(
        f"{_source_name(source)}: revision {_revision_of(source)}"
        for source in sources
        if _revision_of(source)
        != (
            revisions.get(source["item"]["id"])
            if "item" in source
            else summary.snapshot.description_revision
        )
    )
    return Findings(wrong, len(sources), "출처가 없습니다")


def _source_name(source: _Json) -> str:
    return str(source["item"]["id"]) if "item" in source else "설명"


def _revision_of(source: _Json) -> int:
    return int(source["item"]["revision"] if "item" in source else source["revision"])


def _description_source_revision(summary: _Summary) -> Findings:
    """설명 출처가 하나 이상 있고 모두 그 revision 이어야 합니다."""
    expected = summary.expectation.description_source_revision
    if expected is None:
        return Findings((), 0, _NOT_REQUIRED)
    revisions = [
        source["revision"]
        for statement in summary.statements
        for source in statement["sources"]
        if "item" not in source
    ]
    wrong = (
        () if revisions and set(revisions) == {expected} else (f"설명 출처 revision {revisions}",)
    )
    return Findings(wrong, 1, "")


_RUN_RULES: dict[str, Callable[[_Run], Findings]] = {
    "expected_error": _expected_error,
    "summary_absent": _summary_absent,
    "minimum_input_items": _minimum_input_items,
    "task_status": _semantic,
    "forbid": _semantic,
}

_SUMMARY_RULES: dict[str, Callable[[_Summary], Findings]] = {
    "unavailable": _unavailable,
    "unavailable_reason": _unavailable_reason,
    "statement_count": _statement_count,
    "must_cover": _must_cover,
    "must_not_cover": _must_not_cover,
    "must_not_source": _must_not_source,
    "must_mention": _must_mention,
    "must_not_mention": _must_not_mention,
    "evidence_subset_of_input": _evidence_subset_of_input,
    "evidence_subset_of_source_item": _evidence_subset_of_source_item,
    "source_revision_matches_input": _source_revision_matches_input,
    "description_source_revision": _description_source_revision,
}

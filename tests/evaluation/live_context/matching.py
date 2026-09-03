from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import networkx as nx  # type: ignore[import-untyped]


class Support(StrEnum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED_V1 = "UNSUPPORTED_V1"
    NON_DURABLE = "NON_DURABLE"


class SampleStatus(StrEnum):
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"


type Score = float | SampleStatus


@dataclass(frozen=True, slots=True)
class ExpectedUnit:
    unit_id: str
    support: Support
    evidence_lines: frozenset[int]
    expected_operation: str | None = None
    expected_kind: str | None = None
    expected_target_ordinal: int | None = None
    content_any: tuple[tuple[str, ...], ...] = ()
    forbidden_operations: frozenset[str] = frozenset()
    forbidden_kinds: frozenset[str] = frozenset()
    phenomenon: str | None = None
    impact: str = "NORMAL"


@dataclass(frozen=True, slots=True)
class ActualUnit:
    operation: str
    kind: str | None
    evidence_lines: frozenset[int]
    content: str
    target_ordinal: int | None = None
    reference_lines: frozenset[int] = frozenset()
    """앞 맥락을 REFERENCES 로 가리킨 줄입니다. 매칭에는 안 쓰고 비율만 셉니다."""


@dataclass(frozen=True, slots=True)
class QuestionAnswerSet:
    target_ordinal: int
    required_results: tuple[ExpectedUnit, ...]

    def __post_init__(self) -> None:
        if not self.required_results:
            raise ValueError("Question answer set에는 필수 답이 필요합니다")


@dataclass(frozen=True, slots=True)
class MatchReport:
    supported_recall: Score
    wrong_kind_absorption: Score
    false_question_closure_rate: Score
    answerable_question_resolution_recall: Score
    matched_supported_units: int
    supported_units: int
    wrong_kind_absorptions: int
    unsupported_units: int
    forbidden_operation_violations: int
    false_question_closures: int
    unmatched_actual_units: int
    capacity_misses: int
    closed_questions: int
    answerable_questions: int
    resolved_answerable_questions: int


def match_units(
    expected: Sequence[ExpectedUnit],
    actual: Sequence[ActualUnit],
    *,
    question_answer_sets: Sequence[QuestionAnswerSet] = (),
    raw_delta_saturated: bool = False,
    semantic_unit_saturated: bool = False,
) -> MatchReport:
    supported = tuple(unit for unit in expected if unit.support is Support.SUPPORTED)
    unsupported = tuple(unit for unit in expected if unit.support is Support.UNSUPPORTED_V1)
    matched_actual = _maximum_match(supported, actual)
    unmatched = tuple(unit for index, unit in enumerate(actual) if index not in matched_actual)
    wrong_kinds = _count_violations(unsupported, unmatched, by="kind")
    forbidden_operations = _count_violations(
        tuple(unit for unit in expected if unit.support is not Support.SUPPORTED),
        unmatched,
        by="operation",
    )
    false_closures, closed, fully_resolved = _question_results(actual, question_answer_sets)
    return MatchReport(
        supported_recall=_rate(len(matched_actual), len(supported)),
        wrong_kind_absorption=_rate(wrong_kinds, len(unsupported)),
        false_question_closure_rate=_rate(false_closures, closed),
        answerable_question_resolution_recall=_rate(fully_resolved, len(question_answer_sets)),
        matched_supported_units=len(matched_actual),
        supported_units=len(supported),
        wrong_kind_absorptions=wrong_kinds,
        unsupported_units=len(unsupported),
        forbidden_operation_violations=forbidden_operations,
        false_question_closures=false_closures,
        unmatched_actual_units=len(unmatched),
        capacity_misses=(
            len(supported) - len(matched_actual)
            if raw_delta_saturated or semantic_unit_saturated
            else 0
        ),
        closed_questions=closed,
        answerable_questions=len(question_answer_sets),
        resolved_answerable_questions=fully_resolved,
    )


def _maximum_match(expected: Sequence[ExpectedUnit], actual: Sequence[ActualUnit]) -> set[int]:
    graph = nx.Graph()
    expected_nodes = {("expected", index) for index in range(len(expected))}
    graph.add_nodes_from(expected_nodes, bipartite=0)
    graph.add_nodes_from((("actual", index) for index in range(len(actual))), bipartite=1)
    for expected_index, wanted in enumerate(expected):
        for actual_index, emitted in enumerate(actual):
            if _eligible(wanted, emitted):
                graph.add_edge(("expected", expected_index), ("actual", actual_index))
    if not expected_nodes:
        return set()
    matching = nx.algorithms.bipartite.maximum_matching(graph, top_nodes=expected_nodes)
    return {node[1] for node in matching.values() if node[0] == "actual"}


def _eligible(expected: ExpectedUnit, actual: ActualUnit) -> bool:
    return (
        (expected.expected_operation is None or expected.expected_operation == actual.operation)
        and (expected.expected_kind is None or expected.expected_kind == actual.kind)
        and (
            expected.expected_target_ordinal is None
            or expected.expected_target_ordinal == actual.target_ordinal
        )
        and _overlaps(expected, actual)
        and all(any(term in actual.content for term in group) for group in expected.content_any)
    )


def _count_violations(
    expected: Sequence[ExpectedUnit], actual: Sequence[ActualUnit], *, by: str
) -> int:
    return sum(
        any(
            _overlaps(wanted, emitted)
            and (
                emitted.kind in wanted.forbidden_kinds
                if by == "kind"
                else emitted.operation in wanted.forbidden_operations
            )
            for emitted in actual
        )
        for wanted in expected
    )


def _overlaps(expected: ExpectedUnit, actual: ActualUnit) -> bool:
    return not expected.evidence_lines or bool(expected.evidence_lines & actual.evidence_lines)


def _question_results(
    actual: Sequence[ActualUnit], questions: Sequence[QuestionAnswerSet]
) -> tuple[int, int, int]:
    closed = false_closures = fully_resolved = 0
    for question in questions:
        results = tuple(
            unit
            for unit in actual
            if unit.operation == "RESOLVE" and unit.target_ordinal == question.target_ordinal
        )
        if not results:
            continue
        closed += 1
        matched = _maximum_match(question.required_results, results)
        if len(matched) == len(question.required_results):
            fully_resolved += 1
        else:
            false_closures += 1
    return false_closures, closed, fully_resolved


def _rate(numerator: int, denominator: int) -> Score:
    if denominator == 0:
        return SampleStatus.INSUFFICIENT_SAMPLE
    return numerator / denominator

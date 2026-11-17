from typing import Any

from heymoa.domain.value_objects.proposals.change import Operation
from tests.evaluation.live_context._case_contract.models import (
    KINDS,
    PHENOMENA,
    AnnotatedCase,
    EvaluationPins,
)
from tests.evaluation.live_context._case_contract.primitives import (
    dict_,
    expect,
    integer,
    integer_list,
    keys,
    list_,
    object_,
    optional_integer,
    optional_string,
    string,
    string_list,
    strings,
)
from tests.evaluation.live_context._case_contract.snapshot import parse_snapshot
from tests.evaluation.live_context._case_contract.validation import (
    validate_expected,
    validate_provenance,
)
from tests.evaluation.live_context.loading import CaseIdentity, Split
from tests.evaluation.live_context.matching import ExpectedUnit, QuestionAnswerSet, Support
from tests.evaluation.live_context.private_contract import PrivateEvalError, PrivateSegmentRecord

OPERATIONS = tuple(item.value for item in Operation)


def parse_case(
    value: dict[str, Any],
    records: dict[str, PrivateSegmentRecord],
    pins: EvaluationPins,
    human_hashes: dict[str, str],
    codex_hashes: dict[str, str],
    item_ids_by_case: dict[str, frozenset[str]],
) -> AnnotatedCase:
    keys(
        value,
        {
            "caseId",
            "corpusMeetingKey",
            "split",
            "meetingType",
            "snapshot",
            "semanticUnits",
            "questionAnswerSets",
            "annotation",
        },
        "annotation case",
    )
    case_id = string(value, "caseId")
    meeting_key = string(value, "corpusMeetingKey")
    split = _split(value)
    meeting_type = string(value, "meetingType")
    units_raw = list_(value, "semanticUnits")
    questions_raw = list_(value, "questionAnswerSets")
    validate_provenance(
        object_(value, "annotation"),
        units_raw,
        questions_raw,
        pins,
        human_hashes.get(case_id),
        codex_hashes.get(case_id),
    )
    snapshot = parse_snapshot(
        object_(value, "snapshot"), case_id, meeting_key, split.value, meeting_type, records
    )
    units = tuple(_unit(item) for item in units_raw)
    questions = tuple(_question(item) for item in questions_raw)
    validate_expected(snapshot, units, questions, item_ids_by_case.get(case_id))
    return AnnotatedCase(
        case_id,
        CaseIdentity(meeting_key, split),
        meeting_type,
        snapshot,
        units,
        questions,
    )


def _unit(value: object) -> ExpectedUnit:
    item = dict_(value, "semanticUnit")
    keys(
        item,
        {
            "unitId",
            "support",
            "phenomenon",
            "impact",
            "evidenceLines",
            "expectedOperation",
            "expectedKind",
            "expectedTargetOrdinal",
            "contentAny",
            "forbiddenOperations",
            "forbiddenKinds",
        },
        "semanticUnit",
    )
    try:
        support = Support(string(item, "support"))
    except ValueError:
        raise PrivateEvalError("support mismatch") from None
    phenomenon = item.get("phenomenon")
    expect(phenomenon is None or phenomenon in PHENOMENA, "phenomenon mismatch")
    expect(
        (support is Support.UNSUPPORTED_V1) == (phenomenon is not None),
        "support/phenomenon mismatch",
    )
    impact = string(item, "impact")
    expect(impact in {"HIGH", "NORMAL"}, "impact mismatch")
    operation = optional_string(item, "expectedOperation")
    kind = optional_string(item, "expectedKind")
    forbidden_operations = string_list(item, "forbiddenOperations")
    forbidden_kinds = string_list(item, "forbiddenKinds")
    expect(operation is None or operation in OPERATIONS, "expectedOperation mismatch")
    expect(kind is None or kind in KINDS, "expectedKind mismatch")
    expect(set(forbidden_operations) <= set(OPERATIONS), "forbiddenOperations mismatch")
    expect(set(forbidden_kinds) <= set(KINDS), "forbiddenKinds mismatch")
    expect(
        support is not Support.SUPPORTED or operation is not None, "supported operation required"
    )
    expect(support is not Support.SUPPORTED or kind is not None, "supported kind required")
    return ExpectedUnit(
        string(item, "unitId"),
        support,
        frozenset(integer_list(item, "evidenceLines")),
        operation,
        kind,
        optional_integer(item, "expectedTargetOrdinal"),
        tuple(tuple(strings(group, "contentAny group")) for group in list_(item, "contentAny")),
        frozenset(forbidden_operations),
        frozenset(forbidden_kinds),
        phenomenon,
        impact,
    )


def _question(value: object) -> QuestionAnswerSet:
    item = dict_(value, "questionAnswerSet")
    keys(item, {"targetOrdinal", "requiredResults"}, "questionAnswerSet")
    return QuestionAnswerSet(
        integer(item, "targetOrdinal"),
        tuple(_unit(unit) for unit in list_(item, "requiredResults")),
    )


def _split(value: dict[str, Any]) -> Split:
    try:
        return Split(string(value, "split"))
    except ValueError:
        raise PrivateEvalError("split mismatch") from None

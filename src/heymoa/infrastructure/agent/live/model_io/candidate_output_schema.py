"""S1 provider schema를 정책 상한만으로 결정론적으로 만듭니다."""

from copy import deepcopy
from functools import lru_cache
from typing import Any

from heymoa.application.dto.live.candidate_units import CandidateReason
from heymoa.domain.value_objects.change import MAX_CITATIONS, Operation
from heymoa.domain.value_objects.proposition_definition import CREATED_PROPOSITION_KINDS

type JsonSchema = dict[str, Any]

_QUALIFIER_FIELDS = (
    "subject",
    "action_or_state",
    "target",
    "modality",
    "condition",
    "time",
    "scope",
)
_CLUSTER_ROLES = ["NOISE", "CONTEXT_ONLY", "PROPOSITION_CANDIDATE", "UNRESOLVED"]
_VERDICTS = ["ACCEPT", "ABSTAIN", "REJECT"]
_EVIDENCE_ROLES = ["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]


def _object(properties: JsonSchema) -> JsonSchema:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _array(ref: str, maximum: int, *, minimum: int = 0) -> JsonSchema:
    return {
        "type": "array",
        "items": {"$ref": f"#/$defs/{ref}"},
        "minItems": minimum,
        "maxItems": maximum,
    }


def _integer_array(values: list[int], *, minimum: int = 0) -> JsonSchema:
    return {
        "type": "array",
        "items": {"type": "integer", "enum": values},
        "minItems": minimum,
        "maxItems": len(values),
    }


def _cluster_schema(
    item_ordinals: list[int], batch_lines: list[int], window_lines: list[int]
) -> JsonSchema:
    return _object(
        {
            "ordinal": {"type": "integer", "enum": item_ordinals},
            "batch_lines": _integer_array(batch_lines, minimum=1),
            "window_lines": _integer_array(window_lines),
            "role": {"type": "string", "enum": _CLUSTER_ROLES},
        }
    )


def _draft_schema(
    item_ordinals: list[int], window_lines: list[int], max_candidate_codepoints: int
) -> JsonSchema:
    nullable_text = {
        "type": ["string", "null"],
        "minLength": 1,
        "maxLength": max_candidate_codepoints,
    }
    return _object(
        {
            "ordinal": {"type": "integer", "enum": item_ordinals},
            "cluster": {"type": "integer", "enum": item_ordinals},
            "verdict": {"type": "string", "enum": _VERDICTS},
            "reason": {
                "type": ["string", "null"],
                "enum": [*(reason.value for reason in CandidateReason), None],
            },
            "kind": {
                "type": ["string", "null"],
                "enum": [*(kind.value for kind in CREATED_PROPOSITION_KINDS), None],
            },
            "content": nullable_text,
            "qualifier": {"$ref": "#/$defs/Qualifier"},
            "evidence": _array("Evidence", MAX_CITATIONS),
            "references": _integer_array(window_lines) | {"maxItems": MAX_CITATIONS},
        }
    )


def _transition_schema(item_ordinals: list[int], slots: list[int]) -> JsonSchema:
    return _object(
        {
            "group": {"type": "integer", "enum": item_ordinals},
            "result": {"type": "integer", "enum": item_ordinals},
            "drafts": _integer_array(item_ordinals, minimum=1),
            "operation": {"type": "string", "enum": [item.value for item in Operation]},
            "target": {"type": ["integer", "null"], "enum": [*slots, None]},
            "expected_target_revision": {"type": ["integer", "null"]},
        }
    )


@lru_cache(maxsize=8)
def _schema(
    max_batch_lines: int,
    max_slots: int,
    max_items: int,
    max_window_lines: int,
    max_candidate_codepoints: int,
) -> JsonSchema:
    batch_lines = list(range(1, max_batch_lines + 1))
    window_lines = list(range(1, max_window_lines + 1))
    slots = list(range(1, max_slots + 1))
    items = list(range(1, max_items + 1))
    root = _object(
        {
            "clusters": _array("Cluster", max_items),
            "drafts": _array("Draft", max_items),
            "transitions": _array("Transition", max_items),
        }
    )
    root["$defs"] = {
        "Qualifier": _object(
            dict.fromkeys(
                _QUALIFIER_FIELDS,
                {
                    "type": ["string", "null"],
                    "minLength": 1,
                    "maxLength": max_candidate_codepoints,
                },
            )
        ),
        "Evidence": _object(
            {
                "line": {"type": "integer", "enum": batch_lines},
                "role": {"type": "string", "enum": _EVIDENCE_ROLES},
            }
        ),
        "Cluster": _cluster_schema(items, batch_lines, window_lines),
        "Draft": _draft_schema(items, window_lines, max_candidate_codepoints),
        "Transition": _transition_schema(items, slots),
    }
    return {"name": "live_candidate", "schema": root, "strict": True}


def build_candidate_output_schema(
    max_batch_lines: int,
    max_slots: int,
    max_items: int,
    max_window_lines: int,
    max_candidate_codepoints: int = 500,
) -> JsonSchema:
    """실제 cycle 값이 아닌 정책 상한만 받아 재사용 가능한 schema를 만듭니다."""
    return deepcopy(
        _schema(
            max_batch_lines,
            max_slots,
            max_items,
            max_window_lines,
            max_candidate_codepoints,
        )
    )

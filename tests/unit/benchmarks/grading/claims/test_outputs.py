"""판정자 도구 스키마가 판정자 계열이 받는 모양인지 봅니다."""

from typing import Any

import pytest
from pydantic import BaseModel

from benchmarks.grading.claims.model_io.outputs import (
    ClaimCoverage,
    ClaimDecomposition,
    ClaimLabel,
    PairComparison,
    RelationValidity,
)

SCHEMAS = [ClaimDecomposition, ClaimLabel, ClaimCoverage, RelationValidity, PairComparison]


def _nodes(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        return [node, *(found for value in node.values() for found in _nodes(value))]
    if isinstance(node, list):
        return [found for value in node for found in _nodes(value)]
    return []


@pytest.mark.parametrize("schema", SCHEMAS)
def test_정수_enum_이_없다(schema: type[BaseModel]) -> None:
    enums = [node["enum"] for node in _nodes(schema.model_json_schema()) if "enum" in node]
    assert not [values for values in enums if any(isinstance(v, int) for v in values)]


@pytest.mark.parametrize("schema", SCHEMAS)
def test_참조_옆에_키워드가_없다(schema: type[BaseModel]) -> None:
    nodes = _nodes(schema.model_json_schema())
    assert [node for node in nodes if "$ref" in node and len(node) > 1] == []


def test_분해의_출처는_하나_이상이어야_한다() -> None:
    claim: dict[str, object] = {
        "text": "배포 기한은 금요일이다",
        "kind": "결정",
        "origins": [],
        "merge_reason": None,
    }
    with pytest.raises(ValueError):
        ClaimDecomposition.model_validate({"claims": [claim], "empty_reason": None})

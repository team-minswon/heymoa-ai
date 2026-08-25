from typing import cast

import pytest
from pydantic import TypeAdapter, ValidationError

from heymoa.infrastructure.agent.live.schema import (
    CreateDelta,
    ModelDelta,
    RawModelOutput,
    ReaffirmDelta,
    ResolveDelta,
)


def _evidence(role: str = "SUPPORTS", line: object = 1) -> dict[str, object]:
    return {"role": role, "line": line}


def _create(**extra: object) -> dict[str, object]:
    value: dict[str, object] = {
        "operation": "CREATE",
        "resultKind": "DECISION",
        "content": "금요일에 배포한다",
        "evidence": [_evidence()],
        "contextAnchors": [],
    }
    value.update(extra)
    return value


def _target_delta(operation: str, **extra: object) -> dict[str, object]:
    value: dict[str, object] = {
        "operation": operation,
        "targetOrdinal": 1,
        "expectedTargetRevision": 3,
        "evidence": [_evidence()],
        "contextAnchors": [],
    }
    if operation in {"AMEND", "CORRECT"}:
        value["content"] = "금요일 오후에 배포한다"
    if operation == "RETRACT":
        value["evidence"] = [_evidence("RETRACTS")]
    value.update(extra)
    return value


def _resolve(**extra: object) -> dict[str, object]:
    value: dict[str, object] = {
        "operation": "RESOLVE",
        "targetOrdinal": 1,
        "expectedTargetRevision": 3,
        "results": [
            {
                "resultKind": "STATUS_REPORT",
                "content": "배포는 완료됐다",
                "evidence": [_evidence()],
                "contextAnchors": [],
            }
        ],
    }
    value.update(extra)
    return value


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (_create(targetOrdinal=1), "targetOrdinal"),
        (_target_delta("REAFFIRM", content="바뀐 값"), "content"),
        (_target_delta("RETRACT", resultKind="DECISION"), "resultKind"),
        (_target_delta("AMEND", evidence=[_evidence("REFUTES")]), "evidence"),
        (_resolve(resultKind="DECISION"), "resultKind"),
    ],
)
def test_operation별_금지_필드와_role을_거부한다(raw: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        TypeAdapter(ModelDelta).validate_python(raw)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (_create(resultKind=None), "resultKind"),
        (_target_delta("AMEND", expectedTargetRevision=None), "expectedTargetRevision"),
        (_target_delta("RETRACT", evidence=None), "evidence"),
        (_resolve(results=[]), "results"),
    ],
)
def test_operation별_필수_필드는_alias_이름으로_요구한다(
    raw: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        TypeAdapter(ModelDelta).validate_python(raw)


@pytest.mark.parametrize("bad_line", ["2", True, 2.0])
def test_line은_json_type_coercion을_허용하지_않는다(bad_line: object) -> None:
    with pytest.raises(ValidationError, match="line"):
        TypeAdapter(ModelDelta).validate_python(_create(evidence=[_evidence(line=bad_line)]))


@pytest.mark.parametrize("bad_ordinal", ["1", True, 1.0])
def test_target_ordinal은_json_type_coercion을_허용하지_않는다(
    bad_ordinal: object,
) -> None:
    with pytest.raises(ValidationError, match="targetOrdinal"):
        TypeAdapter(ModelDelta).validate_python(
            _target_delta("REAFFIRM", targetOrdinal=bad_ordinal)
        )


def test_alias를_wire_이름으로_받고_dump도_wire_이름을_쓴다() -> None:
    parsed = CreateDelta.model_validate(_create())

    assert parsed.model_dump(by_alias=True) == _create()
    assert "result_kind" not in parsed.model_dump(by_alias=True)
    assert "context_anchors" not in parsed.model_dump(by_alias=True)


def test_context_anchors는_누락하면_빈_list로_해석한다() -> None:
    create = _create()
    create.pop("contextAnchors")
    reaffirm = _target_delta("REAFFIRM")
    reaffirm.pop("contextAnchors")
    resolve = _resolve(
        results=[
            {
                "resultKind": "STATUS_REPORT",
                "content": "배포는 완료됐다",
                "evidence": [_evidence()],
            }
        ]
    )

    assert CreateDelta.model_validate(create).context_anchors == []
    assert ReaffirmDelta.model_validate(reaffirm).context_anchors == []
    assert ResolveDelta.model_validate(resolve).results[0].context_anchors == []


@pytest.mark.parametrize("content", ["", "가" * 501])
def test_delta_content는_1자_이상_500자_이하만_받는다(content: str) -> None:
    with pytest.raises(ValidationError, match="content"):
        TypeAdapter(ModelDelta).validate_python(_create(content=content))


def test_delta_content는_500자를_허용한다() -> None:
    parsed = CreateDelta.model_validate(_create(content="가" * 500))

    assert parsed.content == "가" * 500


def test_delta_content는_nfc_정규화_후_길이를_검사한다() -> None:
    parsed = CreateDelta.model_validate(_create(content="e\u0301" * 300))

    assert parsed.content == "é" * 300


@pytest.mark.parametrize("content", ["", "가" * 501])
def test_resolve_result_content도_1자_이상_500자_이하만_받는다(
    content: str,
) -> None:
    raw = _resolve(
        results=[
            {
                "resultKind": "STATUS_REPORT",
                "content": content,
                "evidence": [_evidence()],
                "contextAnchors": [],
            }
        ]
    )

    with pytest.raises(ValidationError, match="content"):
        TypeAdapter(ModelDelta).validate_python(raw)


def test_resolve_result_content도_nfc_정규화_후_길이를_검사한다() -> None:
    raw = _resolve(
        results=[
            {
                "resultKind": "DECISION",
                "content": "e\u0301" * 300,
                "evidence": [_evidence()],
            }
        ]
    )

    parsed: object = TypeAdapter(ModelDelta).validate_python(raw)

    assert isinstance(parsed, ResolveDelta)
    assert parsed.results[0].content == "é" * 300


def test_resolve_result는_question_kind와_top_level_content를_거부한다() -> None:
    raw = _resolve(
        content="top-level content",
        results=[
            {
                "resultKind": "QUESTION",
                "content": "배포됐나요?",
                "evidence": [_evidence()],
                "contextAnchors": [],
            }
        ],
    )

    with pytest.raises(ValidationError, match="content"):
        TypeAdapter(ModelDelta).validate_python(raw)


def test_raw_model_output은_delta를_최대_7개만_받는다() -> None:
    with pytest.raises(ValidationError, match="deltas"):
        RawModelOutput(deltas=[_create() for _ in range(8)])


def test_raw_model_output은_item별_json_value를_파싱하지_않고_보존한다() -> None:
    raw_item = {
        "operation": "CREATE",
        "line": 2,
        "nested": {"number": 1, "flag": True, "none": None, "array": ["2", 2, 2.0]},
    }

    output = RawModelOutput(deltas=[_create(), raw_item])
    preserved = cast(dict[str, object], output.deltas[1])
    nested = cast(dict[str, object], preserved["nested"])

    assert output.deltas[1] == raw_item
    assert isinstance(nested["flag"], bool)

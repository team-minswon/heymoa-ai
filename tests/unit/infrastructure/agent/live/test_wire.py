import pytest
from pydantic import TypeAdapter, ValidationError

from heymoa.infrastructure.agent.live.contract.wire import (
    AmendDelta,
    CreateDelta,
    ModelDelta,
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


def test_역할은_operation_을_가르지_않는다() -> None:
    """wire 계약도 role 로 delta 를 거부하지 않습니다.

    연산마다 role 집합을 강제하던 검증기 여섯을 걷었습니다. 연산이 `project.py` 의 파생이
    된 지금 그 강제는 **파생 규칙과 evidence 가 어긋났다** 는 뜻이 아니라 멀쩡한 명제를
    죽이는 자리였습니다.

    구조 제약은 남습니다 — 없는 필드를 넣거나 필수를 빼면 여전히 거부됩니다.
    """
    for role in ("SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"):
        AmendDelta.model_validate(
            {
                "operation": "AMEND",
                "targetOrdinal": 1,
                "expectedTargetRevision": 3,
                "content": "토요일에 배포한다",
                "evidence": [{"role": role, "line": 1}],
            }
        )

    with pytest.raises(ValidationError):
        AmendDelta.model_validate(
            {
                "operation": "AMEND",
                "targetOrdinal": 1,
                "expectedTargetRevision": 3,
                "content": "토요일에 배포한다",
                "evidence": [{"role": "SUPPORTS", "line": 1}],
                "없는필드": 1,
            }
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

"""모델이 내는 것의 계약입니다.

지키는 것은 넷입니다.
1. **스키마가 상수다** — 이번 cycle 의 값이 문법에 안 들어간다. 캐시 prefix 가 이것에 걸린다
2. 연산 enum 이 없다 — 배열 소속이 그것을 대신한다
3. provider 의 strict 제약 — `additionalProperties: false` 와 전 필드 `required`
4. **봉투는 관대하고 항목은 엄격하다** — 항목 하나가 cycle 을 죽이지 않는다
"""

import json
from typing import Any, cast

from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure.agent.live.model_io.output import (
    RawOutput,
    build_output_schema,
    parse_output,
)
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec

MAX_BATCH_LINES = 40
MAX_SLOTS = 12
MAX_ITEMS = 7
MAX_WINDOW_LINES = 40


def _walk(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(_walk(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_walk(value))
    return found


def _schema() -> dict[str, Any]:
    return build_output_schema(MAX_BATCH_LINES, MAX_SLOTS, MAX_ITEMS, MAX_WINDOW_LINES)


def _root() -> dict[str, Any]:
    return cast(dict[str, Any], _schema()["schema"]["properties"])


def _defs(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], _schema()["schema"]["$defs"][name]["properties"])


def _create(**extra: object) -> dict[str, Any]:
    value: dict[str, Any] = {
        "kind": "DECISION",
        "content": "금요일에 배포한다",
        "answers": None,
        "evidence": [{"role": "SUPPORTS", "line": 1}],
        "references": [],
    }
    value.update(extra)
    return value


def _update(**extra: object) -> dict[str, Any]:
    value: dict[str, Any] = {
        "target": 1,
        "mode": "REPLACE",
        "content": "토요일에 배포한다",
        "evidence": [{"role": "SUPPORTS", "line": 1}],
        "references": [],
    }
    value.update(extra)
    return value


def _parse(
    *,
    creates: list[dict[str, Any]] | None = None,
    updates: list[dict[str, Any]] | None = None,
) -> Any:
    return parse_output(
        RawOutput.model_validate(
            {"analysis": "봅니다", "creates": creates or [], "updates": updates or []}
        )
    )


# --- 스키마가 상수다 ----------------------------------------------------


def test_인자가_정책_상수뿐이라_cycle_값이_들어갈_자리가_없다() -> None:
    """스키마가 메시지보다 앞이라, 여기가 흔들리면 그 뒤가 전부 캐시에서 무효가 됩니다."""
    policy = ClassificationPolicy()

    arguments = (
        policy.max_batch_lines,
        policy.max_shortlist_items,
        policy.max_deltas,
        policy.max_window_lines,
    )

    assert build_output_schema(*arguments) == build_output_schema(*arguments)


def test_line_은_실제_번호가_아니라_1부터_상한까지다() -> None:
    line = _defs("Evidence")["line"]

    assert line["enum"] == list(range(1, MAX_BATCH_LINES + 1))


def test_references_의_line_은_앞_맥락의_번호_공간이다() -> None:
    line = _defs("Reference")["line"]

    assert (line["enum"], line["description"]) == (
        list(range(1, MAX_WINDOW_LINES + 1)),
        "WINDOW의 번호입니다.",
    )


def test_references_에는_role_이_없다() -> None:
    assert list(_defs("Reference")) == ["line"]


def test_references_는_비어_있어도_되고_상한은_인용_상한과_같다() -> None:
    references = _defs("Create")["references"]

    assert (references["minItems"], references["maxItems"]) == (0, 3)


def test_후보는_ordinal이_아니라_슬롯_1부터_12까지다() -> None:
    """전역 ordinal 을 박으면 스키마가 매 cycle 달라집니다. 되돌리는 것은 `project` 입니다."""
    slots = list(range(1, MAX_SLOTS + 1))

    assert _defs("Update")["target"]["enum"] == slots
    assert _defs("Create")["answers"]["enum"] == [*slots, None]


def test_같은_인자면_같은_스키마를_재사용한다() -> None:
    first, second = _schema(), _schema()

    assert first == second
    assert first is not second, "부르는 쪽이 고쳐도 캐시가 오염되지 않아야 한다"


# --- 연산 enum 이 없다 --------------------------------------------------


def test_연산_enum_이_없고_배열_소속이_그것을_대신한다() -> None:
    assert set(_schema()["schema"]["$defs"]) == {"Evidence", "Reference", "Create", "Update"}
    assert not {"op", "operation"} & (set(_defs("Create")) | set(_defs("Update")))


def test_create_에는_target_이_없다() -> None:
    """규칙으로 막는 대신 문법에서 표현 불가능해집니다."""
    assert "target" not in _defs("Create")


def test_mode_에_CORRECT_가_없다() -> None:
    """정정인지는 evidence 의 `REFUTES` 가 이미 말했습니다. 다시 물으면 어긋날 자리만 늡니다."""
    assert _defs("Update")["mode"]["enum"] == ["REPLACE", "CLOSE", "CONFIRM"]


def test_evidence_role_에서_REFERENCES_만_뺀다() -> None:
    """golden 27건 중 0건이었고, 빼야 line 을 batch 로만 좁힐 수 있습니다."""
    assert _defs("Evidence")["role"]["enum"] == [
        "SUPPORTS",
        "REFUTES",
        "CONDITIONS",
        "RETRACTS",
    ]


def test_문법은_역할을_배열별로_좁히지_않는다() -> None:
    """좁히는 것은 항목 검증이 합니다 — 아래 `test_역할은_배열과_mode_마다_좁다`."""
    assert _defs("Create")["evidence"] == _defs("Update")["evidence"]


def test_analysis_가_두_배열_앞이다() -> None:
    """강도가 `none` 이라 여기가 유일한 사고 자리입니다. 뒤에 두면 사후 정당화가 됩니다."""
    assert list(_root()) == ["analysis", "creates", "updates"]


def test_expectedTargetRevision_과_contextAnchors_는_없다() -> None:
    fields = set(_defs("Create")) | set(_defs("Update"))

    assert not fields & {"expectedTargetRevision", "contextAnchors"}


def test_배열_상한은_정책이_정한다() -> None:
    for array in (_root()["creates"], _root()["updates"]):
        assert array["minItems"] == 0, "빈 출력이 가장 흔한 정답이다"
        assert array["maxItems"] == MAX_ITEMS


def test_strict_제약을_모든_object가_지킨다() -> None:
    for node in _walk(_schema()["schema"]):
        if node.get("type") != "object":
            continue
        assert node["additionalProperties"] is False
        assert node["required"] == list(node["properties"]), (
            "strict 모드에는 선택 필드가 없다. 전 필드가 required 여야 한다"
        )


def test_스키마_토큰_예산은_850_이하다() -> None:
    """매 cycle 실리지만 상수라 캐시됩니다. 연산별로 나눴을 때 1,395 tok 이었고, 앞 맥락
    번호 공간(`references`)을 열면서 600 에서 813 이 됐습니다."""
    encoded = json.dumps(_schema(), ensure_ascii=False, separators=(",", ":"))

    assert TiktokenCodec().size_of(encoded) <= 850


# --- 봉투는 관대하고 항목은 엄격하다 ------------------------------------


def test_항목_하나가_어긋나도_나머지는_산다() -> None:
    """배열을 `list[Create]` 로 받으면 봉투가 터져 cycle 이 통째로 죽습니다."""
    parsed = _parse(creates=[_create(content=""), _create()])

    assert (len(parsed.creates), len(parsed.dropped)) == (1, 1)


def test_모르는_필드를_단_항목은_버린다() -> None:
    parsed = _parse(creates=[_create(target=1)])

    assert (parsed.creates, len(parsed.dropped)) == ((), 1)


def test_근거_없는_항목은_버린다() -> None:
    parsed = _parse(creates=[_create(evidence=[])])

    assert (parsed.creates, len(parsed.dropped)) == ((), 1)


def test_버린_update는_겨냥한_슬롯을_들고_간다() -> None:
    parsed = _parse(updates=[_update(content=None)])

    assert [item.target for item in parsed.dropped] == [1]


def test_근거가_셋을_넘는_항목은_버린다() -> None:
    """스키마가 막지만 거부·절단으로 모양이 깨지는 길이 있습니다."""
    evidence = [{"role": "SUPPORTS", "line": line} for line in range(1, 5)]

    assert len(_parse(creates=[_create(evidence=evidence)]).dropped) == 1


def test_참조가_셋을_넘는_항목은_버린다() -> None:
    """`references` 도 인용 상한을 함께 씁니다. 넷을 실으면 합계가 상한을 넘습니다."""
    references = [{"line": line} for line in range(1, 5)]

    assert len(_parse(creates=[_create(references=references)]).dropped) == 1


def test_모르는_mode_는_버린다() -> None:
    parsed = _parse(updates=[_update(mode="CORRECT")])

    assert (parsed.updates, len(parsed.dropped)) == ((), 1)


def test_CLOSE_는_content_없이_RETRACTS로만_선다() -> None:
    """후보를 닫는 동작이라 내용을 안 바꾸고, 철회 근거 말고는 붙을 것이 없습니다."""
    parsed = _parse(
        updates=[_update(mode="CLOSE", content=None, evidence=[{"role": "RETRACTS", "line": 1}])]
    )

    assert len(parsed.updates) == 1


def test_역할은_노드를_죽이지_않는다() -> None:
    """`evidence.role` 은 **간선 라벨**이지 노드의 유효조건이 아닙니다.

    한때 연산마다 role 집합을 강제했습니다 — CREATE 는 SUPPORTS 필수, CLOSE 는 RETRACTS
    만, 같은 식. 연산이 주인공이던 시절의 설계입니다. 연산이 파생으로 내려간 지금 그
    강제는 데이터를 죽이고 있었습니다. 실측에서 이런 것이 통째로 버려졌습니다.

        {"kind":"DECISION","content":"두 방안 중 비용이 저렴한 방안을 선택한다",
         "evidence":[{"role":"CONDITIONS", ...}]}

    명제는 멀쩡한데 라벨이 `SUPPORTS` 가 아니라서 죽었습니다. E4 에서 467 명제 중 17 을
    그렇게 잃었고, role 게이트를 걷자 우리 몫 drop 이 13 → 0 이 되었습니다.
    """
    for evidence in (
        [{"role": "RETRACTS", "line": 1}],
        [{"role": "CONDITIONS", "line": 1}],
        [{"role": "REFUTES", "line": 1}],
    ):
        assert not _parse(updates=[_update(evidence=evidence)]).dropped, evidence
        assert not _parse(creates=[_create(evidence=evidence)]).dropped, evidence


def test_구조_제약은_그대로_막는다() -> None:
    """라벨과 구조를 가릅니다. `mode` 와 `content` 의 관계는 라벨이 아니라 구조입니다.

    provider 스키마에 조건 분기를 넣으면 `anyOf` 가 되고, 실측에서 모델이 한 분기에
    고정되어 델타를 통째로 잃었습니다. 그래서 문법은 평평하게 두고 여기서 막습니다.
    """
    assert len(_parse(updates=[_update(mode="CLOSE")]).dropped) == 1, "CLOSE 는 content 를 비운다"
    assert len(_parse(updates=[_update(content=None)]).dropped) == 1, "REPLACE 는 content 가 있다"


def test_안건과_질의는_새_명제로_만들지_않습니다() -> None:
    assert len(_parse(creates=[_create(kind="AGENDA")]).dropped) == 1
    assert len(_parse(creates=[_create(kind="QUESTION")]).dropped) == 1

    schema = build_output_schema(40, 12, 7, 40)
    kinds = schema["schema"]["$defs"]["Create"]["properties"]["kind"]["enum"]
    assert kinds == ["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT"]


def test_조건만_더하는_보완이_선다() -> None:
    """발화가 뒷받침하는 것은 **더해진 조건**이지 명제 전체의 재진술이 아닙니다.
    `wire.AmendDelta` 가 `required_any={SUPPORTS, CONDITIONS}` 로 허용하는 것을
    좁은 층이 버리면, delta 가 되기 전에 사라져 계층이 어긋난 줄 모릅니다.
    """
    conditions_only = _update(evidence=[{"role": "CONDITIONS", "line": 1}])

    assert len(_parse(updates=[conditions_only]).updates) == 1


def test_모델이_낸_항목_수는_버린_것도_센다() -> None:
    """포화 판정이 이것으로 갑니다. 7개 내고 하나가 어긋났을 때 6으로 세면
    상한에 닿았다는 신호가 사라집니다."""
    parsed = _parse(creates=[_create(), _create(content="")], updates=[_update()])

    assert parsed.count == 3

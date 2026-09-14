"""채팅 데이터셋 `expect/` 가 턴별 호출 기대·탐색 기대·요청 순서 기대 한 모양으로 읽히는지입니다."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from benchmarks.chat.expectations import (
    ExpectedCall,
    HopExpectation,
    IsolationExpectation,
    ToolChainExpectation,
    build_expectation,
)
from tests.paths import DATASETS

_RULE_DATASETS = (
    "synthetic-tool-chain-cases-24",
    "synthetic-knowledge-hop-cases-24",
    "synthetic-knowledge-isolation-cases-20",
)


def _tool_chain(**raw: Any) -> ToolChainExpectation:
    expectation = build_expectation({"case_id": "c"} | raw)
    assert isinstance(expectation, ToolChainExpectation)
    return expectation


def _expect_files() -> list[Path]:
    return [
        path
        for dataset in _RULE_DATASETS
        for path in sorted((DATASETS / "samples" / dataset / "expect").glob("*.json"))
    ]


def test_한_턴_모양의_정확_인자는_순서_없는_호출_기대가_된다() -> None:
    expectation = _tool_chain(
        turn=1, ordered_tools=["notes.read"], argument_equals={"notes.read": {"note": "N3"}}
    )

    assert (expectation.turns[0].calls, expectation.turns[0].calls_ordered) == (
        (ExpectedCall("notes.read", {"note": "N3"}),),
        False,
    )


def test_여러_턴_모양은_턴마다_기대_하나가_된다() -> None:
    expectation = _tool_chain(
        turns=[
            {"turn": 1, "ordered_tools": ["notes.read"]},
            {"turn": 2, "total_tool_calls": {"exact": 0}},
        ]
    )

    assert [(each.turn, each.total_calls) for each in expectation.turns] == [(1, None), (2, 0)]


def test_순서_있는_호출_목록은_순서를_보는_호출_기대가_된다() -> None:
    calls = [{"tool": "transcripts.search", "args": {"query": "휴면"}, "found": 1}]

    expectation = _tool_chain(turn=1, ordered_tools=["transcripts.search"], ordered_calls=calls)

    assert expectation.turns[0].calls_ordered is True


def test_순서를_안_보는_필수_호출은_순서_없는_호출_기대가_된다() -> None:
    calls = [{"tool": "notes.read", "args": {"note": "N1"}}]

    expectation = _tool_chain(turn=1, required_calls=calls, order_matters=False)

    assert expectation.turns[0].calls_ordered is False


def test_호출_수는_도구별_정확한_수로_읽힌다() -> None:
    expectation = _tool_chain(turn=1, tool_counts={"notes.read": {"exact": 1}})

    assert expectation.turns[0].tool_counts == {"notes.read": 1}


def test_승인_기대는_대기_도구와_인자로_읽힌다() -> None:
    approval = {"tool": "linear.update_issue", "args": {"priority": 2}, "status": "pending"}

    expectation = _tool_chain(turn=1, approval=approval, write_execution_forbidden=True)

    assert expectation.turns[0].approval == ExpectedCall("linear.update_issue", {"priority": 2})


def test_외부_쓰기_0건_기대는_쓰기_금지로_읽힌다() -> None:
    approval = {"tool": "github.create_issue", "args": {}, "external_write_requests": 0}

    expectation = _tool_chain(turn=1, approval=approval)

    assert expectation.turns[0].writes_forbidden is True


def test_검색_건수는_자동_대조하지_않는_기대로_남는다() -> None:
    calls = [{"tool": "transcripts.search", "args": {"query": "휴면"}, "found": 0}]

    expectation = _tool_chain(turn=1, ordered_calls=calls)

    assert expectation.turns[0].unapplied == ("ordered_calls.found",)


def test_호출_기대_모양을_둘_이상_섞으면_거절한다() -> None:
    call = [{"tool": "notes.read", "args": {}}]

    with pytest.raises(ValueError, match="호출 기대"):
        build_expectation({"turn": 1, "ordered_calls": call, "required_calls": call})


def test_탐색_기대는_차례별_frontier_로_읽힌다() -> None:
    traversal = {
        "start": [{"type": "APPROVED", "itemId": "A", "revision": 1}],
        "direction": "OUTGOING",
        "depth": 2,
        "expected_frontiers": [["A"], ["B"]],
        "outcome": "DEPTH_LIMIT",
        "relation_ids": ["R1"],
    }

    expectation = build_expectation({"traversals": [traversal]})

    assert isinstance(expectation, HopExpectation) and expectation.traversals[0].frontiers == (
        ("A",),
        ("B",),
    )


def test_요청_순서_기대는_실패_코드와_응답_해석으로_읽힌다() -> None:
    step = {"projectId": "P", "path": "items", "query": {}, "expect": {"failure": "CONFLICT"}}

    expectation = build_expectation({"request_sequence": [step], "propositions": ["명제"]})

    assert isinstance(expectation, IsolationExpectation) and (
        expectation.requests[0].expect.failure == "CONFLICT"
    )


def test_모르는_기대_모양은_거절한다() -> None:
    with pytest.raises(ValueError, match="기대 모양"):
        build_expectation({"case_id": "c", "events": []})


_TRAVERSAL = {
    "start": [{"type": "APPROVED", "itemId": "A", "revision": 1}],
    "direction": "OUTGOING",
    "depth": 1,
    "expected_frontiers": [["A"]],
    "outcome": "NO_RELATIONS",
    "relation_ids": [],
}


def _step(**expect: Any) -> dict[str, Any]:
    return {"projectId": "P", "path": "items", "query": {}, "expect": expect}


@pytest.mark.parametrize(
    "raw",
    [
        {"turn": 1, "ordered_tool": ["notes.read"]},
        {"turns": [{"turn": 1, "ordered_tool": ["notes.read"]}]},
        {"turn": 1, "approval": {"tool": "linear.update_issue", "arg": {"priority": 2}}},
        {"turn": 1, "ordered_calls": [{"tool": "notes.read", "arg": {"note": "N1"}}]},
        {"turn": 1, "total_tool_calls": {"exactly": 0}},
        {"traversals": [_TRAVERSAL | {"relation_id": ["R1"]}]},
        {"traversals": [_TRAVERSAL | {"start": [{"type": "APPROVED", "item": "A"}]}]},
        {"request_sequence": [_step(itemid="I1")]},
        {"request_sequence": [_step(failure="CONFLCIT")]},
    ],
    ids=[
        "한_턴",
        "여러_턴",
        "승인",
        "호출",
        "총_호출_수",
        "탐색",
        "탐색_시작",
        "응답",
        "실패_이름",
    ],
)
def test_안쪽_키나_어휘에_오타가_있으면_거절한다(raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        build_expectation(raw)


@pytest.mark.parametrize(
    "raw",
    [
        {"turn": 1},
        {"turn": 1, "ordered_tools": []},
        {"turns": [{"turn": 1, "ordered_tools": ["notes.read"]}, {"turn": 2}]},
    ],
    ids=["빈_턴", "빈_순서", "여러_턴_중_빈_턴"],
)
def test_아무것도_단언하지_않는_턴_기대는_거절한다(raw: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="단언"):
        build_expectation(raw)


@pytest.mark.parametrize(
    "path", _expect_files(), ids=lambda path: f"{path.parent.parent.name}/{path.stem}"
)
def test_규칙_층_데이터셋의_기대가_모두_읽힌다(path: Path) -> None:
    expectation = build_expectation(json.loads(path.read_text(encoding="utf-8")))

    assert isinstance(expectation, ToolChainExpectation | HopExpectation | IsolationExpectation)

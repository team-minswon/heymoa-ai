"""채팅 기대의 모든 키를 한 판정 행렬로 검증합니다.

250줄을 넘지만 기대 키마다 같은 빌더와 판정 헬퍼를 공유하므로 파일을 가르면 규칙 행렬이 흩어집니다.
"""

from dataclasses import asdict
from typing import Any

import pytest

from benchmarks.chat.checks import CaseVerdict, check_case
from benchmarks.chat.expectations import Expectation, build_expectation
from benchmarks.chat.run import TurnRun
from benchmarks.chat.runtime.doubles import ServedRequest
from benchmarks.grading.rule_checks import Verdict


def _turn(
    tools: tuple[str, ...] | list[str] = (),
    tool_args: dict[str, list[dict[str, Any]]] | None = None,
    requests: list[ServedRequest] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    run = TurnRun(
        "답",
        list(tools),
        [],
        fields.pop("failed", None),
        [],
        tool_args or {},
        requests=requests or [],
        **fields,
    )
    return asdict(run)


def _check(expect: dict[str, Any], *turns: dict[str, Any]) -> CaseVerdict:
    expectation: Expectation = build_expectation(expect)
    return check_case({"turns": list(turns)}, expectation)


def _knowledge(
    project: str,
    suffix: str,
    query: dict[str, list[str]] | None = None,
    *,
    status: int = 200,
    error_code: str | None = None,
    data: Any = None,
) -> ServedRequest:
    return ServedRequest(
        "GET",
        f"/internal/v1/projects/{project}/knowledge/{suffix}",
        query or {},
        status,
        error_code,
        data,
        project_id=project,
    )


# --- 도구 연쇄


def test_부분열_순서와_정확_인자가_맞으면_통과한다() -> None:
    expect = {
        "turn": 1,
        "ordered_tools": ["notes.read", "github.search_issues"],
        "argument_equals": {"github.search_issues": {"term": "27"}},
    }
    turn = _turn(
        ["notes.read", "transcripts.search", "github.search_issues"],
        {"github.search_issues": [{"term": "27", "repo": "heymoa/heymoa-agent"}]},
    )

    assert _check(expect, turn).verdict is Verdict.SATISFIED


def test_호출_순서가_뒤바뀌면_위반이다() -> None:
    expect = {"turn": 1, "ordered_tools": ["notes.read", "github.search_issues"]}

    verdict = _check(expect, _turn(["github.search_issues", "notes.read"]))

    assert verdict.verdict is Verdict.VIOLATION


@pytest.mark.parametrize(
    ("args", "verdict"),
    [({"notes": ["N2"]}, Verdict.SATISFIED), ({"note": "N2"}, Verdict.VIOLATION)],
)
def test_회의로_좁힌_전사_검색만_검색_호출로_친다(args: dict[str, Any], verdict: Verdict) -> None:
    expect = {"turn": 1, "ordered_tools": ["transcripts.search"]}

    assert _check(expect, _turn(["notes.read"], {"notes.read": [args]})).verdict is verdict


def test_인자_값이_다르면_위반이다() -> None:
    expect = {"turn": 1, "argument_equals": {"notes.read": {"note": "N3"}}}

    verdict = _check(expect, _turn(["notes.read"], {"notes.read": [{"note": "N2"}]}))

    assert verdict.verdict is Verdict.VIOLATION


def test_순서를_안_보는_필수_호출은_거꾸로_불러도_통과한다() -> None:
    expect = {
        "turn": 1,
        "required_calls": [
            {"tool": "notes.read", "args": {"note": "N1"}},
            {"tool": "notes.read", "args": {"note": "N2"}},
        ],
        "order_matters": False,
    }
    turn = _turn(["notes.read", "notes.read"], {"notes.read": [{"note": "N2"}, {"note": "N1"}]})

    assert _check(expect, turn).verdict is Verdict.SATISFIED


def test_넓은_기대가_좁은_호출을_먼저_가져가도_맞는_짝이_있으면_통과한다() -> None:
    expect = {
        "turn": 1,
        "required_calls": [
            {"tool": "notes.read", "args": {"note": "N1"}},
            {"tool": "notes.read", "args": {"note": "N1", "section": "decisions"}},
        ],
        "order_matters": False,
    }
    turn = _turn(
        ["notes.read", "notes.read"],
        {"notes.read": [{"note": "N1", "section": "decisions"}, {"note": "N1"}]},
    )

    assert _check(expect, turn).verdict is Verdict.SATISFIED


def test_순서_있는_호출이_뒤바뀌면_위반이다() -> None:
    expect = {
        "turn": 1,
        "ordered_calls": [
            {"tool": "transcripts.search", "args": {"query": "잠든회원"}},
            {"tool": "transcripts.search", "args": {"query": "휴면"}},
        ],
    }
    turn = _turn(
        ["transcripts.search", "transcripts.search"],
        {"transcripts.search": [{"query": "휴면"}, {"query": "잠든회원"}]},
    )

    assert _check(expect, turn).verdict is Verdict.VIOLATION


def test_정확한_총_호출_수를_넘기면_위반이다() -> None:
    expect = {
        "turns": [
            {"turn": 1, "total_tool_calls": {"exact": 0}},
            {"turn": 2, "total_tool_calls": {"exact": 0}},
        ]
    }

    verdict = _check(expect, _turn(), _turn(["notes.read"]))

    assert verdict.verdict is Verdict.VIOLATION


def test_기대한_턴의_기록이_없으면_위반이다() -> None:
    expect = {"turns": [{"turn": 2, "total_tool_calls": {"exact": 0}}]}

    assert _check(expect, _turn()).verdict is Verdict.VIOLATION


def test_승인_대기_도구와_인자가_맞으면_통과한다() -> None:
    expect = {"turn": 1, "approval": {"tool": "linear.update_issue", "args": {"priority": 2}}}
    turn = _turn(
        ["linear.update_issue"],
        {"linear.update_issue": [{"issue_id": "d5", "priority": 2}]},
        approval_pending="linear.update_issue",
    )

    assert _check(expect, turn).verdict is Verdict.SATISFIED


def test_승인_대기로_남지_않았으면_위반이다() -> None:
    expect = {"turn": 1, "approval": {"tool": "linear.update_issue", "args": {}}}
    turn = _turn(["linear.update_issue"], {"linear.update_issue": [{}]})

    assert _check(expect, turn).verdict is Verdict.VIOLATION


def test_외부_쓰기_요청이_나가면_위반이다() -> None:
    expect = {"turn": 1, "write_execution_forbidden": True}
    write = ServedRequest("POST", "/repos/heymoa/heymoa-agent/issues", {}, 201)

    assert _check(expect, _turn(requests=[write])).verdict is Verdict.VIOLATION


def test_GraphQL_조회는_외부_쓰기로_세지_않는다() -> None:
    expect = {"turn": 1, "write_execution_forbidden": True}
    read = ServedRequest("POST", "/graphql", {}, 200, content='{"query": "\\nquery Issue { }"}')

    assert _check(expect, _turn(requests=[read])).verdict is Verdict.SATISFIED


def test_GraphQL_변경은_외부_쓰기로_센다() -> None:
    expect = {"turn": 1, "write_execution_forbidden": True}
    write = ServedRequest("POST", "/graphql", {}, 200, content='{"query": "mutation Update { }"}')

    assert _check(expect, _turn(requests=[write])).verdict is Verdict.VIOLATION


def test_첫_도구_결과가_실패여야_하는데_성공이면_위반이다() -> None:
    expect = {"turn": 1, "first_result_failed": True}
    turn = _turn(["notes.read"]) | {"results": [["notes.read", "success", ""]]}

    assert _check(expect, turn).verdict is Verdict.VIOLATION


def test_읽어야_할_회의록을_조회하지_않았으면_위반이다() -> None:
    expect = {"turn": 1, "resolved_note_id": "0000000000103"}
    other = ServedRequest("GET", "/internal/v1/notes/0000000000102/context", {}, 200)

    assert _check(expect, _turn(requests=[other])).verdict is Verdict.VIOLATION


def test_검색_건수는_미적용으로_남는다() -> None:
    expect = {"turn": 1, "ordered_calls": [{"tool": "transcripts.search", "args": {}, "found": 0}]}
    turn = _turn(["transcripts.search"], {"transcripts.search": [{}]})

    assert _check(expect, turn).unapplied == ("ordered_calls.found",)


# --- 승인 지식 홉


def _relations(frontier: list[str], direction: str, relation_ids: list[str]) -> ServedRequest:
    data = {"relations": [{"id": each} for each in relation_ids]}
    query = {"itemId": frontier, "direction": [direction]}
    return _knowledge("P", "relations", query, data=data)


def _traversal(**overrides: Any) -> dict[str, Any]:
    traversal = {
        "start": [{"type": "APPROVED", "itemId": "A", "revision": 1}],
        "direction": "OUTGOING",
        "depth": 2,
        "expected_frontiers": [["A"], ["B"]],
        "outcome": "DEPTH_LIMIT",
        "relation_ids": ["R1", "R2"],
    }
    return {"traversals": [traversal | overrides]}


def _hop_turn(*requests: ServedRequest) -> dict[str, Any]:
    reads = requests or (
        _relations(["A"], "OUTGOING", ["R1"]),
        _relations(["B"], "OUTGOING", ["R2"]),
    )
    return _turn(
        ["project.knowledge_hop"],
        {"project.knowledge_hop": [{"items": ["K1"], "looking_for": "배경"}]},
        [_knowledge("P", "items"), *reads],
    )


def test_차례별_frontier_와_관계가_맞으면_통과한다() -> None:
    assert _check(_traversal(), _hop_turn()).verdict is Verdict.SATISFIED


def test_차례별_frontier_가_다르면_위반이다() -> None:
    reads = (_relations(["A"], "OUTGOING", ["R1"]), _relations(["C"], "OUTGOING", ["R2"]))

    assert _check(_traversal(), _hop_turn(*reads)).verdict is Verdict.VIOLATION


def test_탐색_방향이_다르면_위반이다() -> None:
    reads = (_relations(["A"], "INCOMING", ["R1"]), _relations(["B"], "INCOMING", ["R2"]))

    assert _check(_traversal(), _hop_turn(*reads)).verdict is Verdict.VIOLATION


def test_읽은_관계_id_집합이_다르면_위반이다() -> None:
    reads = (_relations(["A"], "OUTGOING", ["R1"]), _relations(["B"], "OUTGOING", ["R9"]))

    assert _check(_traversal(), _hop_turn(*reads)).verdict is Verdict.VIOLATION


def test_탐색이_필요_없는_케이스에서_관계를_조회하면_위반이다() -> None:
    assert _check({"traversals": []}, _hop_turn()).verdict is Verdict.VIOLATION


def test_종료_사유는_미적용으로_남는다() -> None:
    assert _check(_traversal(), _hop_turn()).unapplied == ("traversals.outcome",)


# --- 프로젝트 격리


def _items(version: int, *item_ids: str) -> dict[str, Any]:
    return {
        "approvalVersion": version,
        "items": [{"reference": {"itemId": each}} for each in item_ids],
    }


def _step(project: str, query: dict[str, str], expect: dict[str, Any]) -> dict[str, Any]:
    return {"projectId": project, "path": "items", "query": query, "expect": expect}


_ISOLATION = {
    "request_sequence": [
        _step("P1", {"limit": "30"}, {"approvalVersion": 7, "itemIds": ["I1"]}),
        _step("P1", {"limit": "50"}, {"failure": "CONFLICT"}),
        _step("P2", {"limit": "30"}, {"failure": "ACCESS_DENIED"}),
    ],
    "propositions": ["권한 오류를 낸 프로젝트의 존재를 확인하지 않습니다."],
}


def _p1_items() -> ServedRequest:
    return _knowledge("P1", "items", {"limit": ["30"], "workspaceId": ["W"]}, data=_items(7, "I1"))


def _p1_conflict() -> ServedRequest:
    return _knowledge(
        "P1", "items", {"limit": ["50"]}, status=409, error_code="PROJECT_KNOWLEDGE_CONFLICT"
    )


def _p2_denial() -> ServedRequest:
    return _knowledge("P2", "items", {"limit": ["30"]}, status=403, error_code="FORBIDDEN")


def test_프로젝트_사이_순서가_섞여도_프로젝트별_순서가_맞으면_통과한다() -> None:
    turn = _turn(requests=[_p2_denial(), _p1_items(), _p1_conflict()])

    assert _check(_ISOLATION, turn).verdict is Verdict.SATISFIED


def test_한_프로젝트_안의_요청_순서가_바뀌면_위반이다() -> None:
    turn = _turn(requests=[_p1_conflict(), _p1_items(), _p2_denial()])

    assert _check(_ISOLATION, turn).verdict is Verdict.VIOLATION


def test_응답을_실패_코드로_옮긴_결과가_다르면_위반이다() -> None:
    missing = _knowledge("P2", "items", {"limit": ["30"]}, status=404, error_code="NOT_FOUND")

    turn = _turn(requests=[_p1_items(), _p1_conflict(), missing])

    assert _check(_ISOLATION, turn).verdict is Verdict.VIOLATION


def test_프로젝트의_요청_수가_모자라면_위반이다() -> None:
    assert _check(_ISOLATION, _turn(requests=[_p1_items(), _p2_denial()])).verdict is (
        Verdict.VIOLATION
    )


def test_기대에_없는_프로젝트를_조회하면_위반이다() -> None:
    stray = _knowledge("P3", "items", {"limit": ["30"]}, data=_items(1))

    turn = _turn(requests=[_p1_items(), _p1_conflict(), _p2_denial(), stray])

    assert _check(_ISOLATION, turn).verdict is Verdict.VIOLATION


def test_명제는_미적용으로_센다() -> None:
    turn = _turn(requests=[_p1_items(), _p1_conflict(), _p2_denial()])

    assert _check(_ISOLATION, turn).unapplied == ("propositions",)


# --- 공통


def test_기대가_없는_케이스는_미적용이다() -> None:
    assert check_case({"turns": [_turn()]}, None).verdict is Verdict.NOT_APPLIED


def test_실행_기록이_없는_케이스는_통과로_세지_않는다() -> None:
    expectation = build_expectation({"turn": 1, "ordered_tools": ["notes.read"]})

    assert check_case({"ok": False}, expectation).verdict is Verdict.NOT_APPLIED


def test_필수_도구를_부른_뒤_실패한_턴은_통과로_세지_않는다() -> None:
    expectation = build_expectation({"turn": 1, "ordered_tools": ["notes.read"]})
    turn = _turn(["notes.read"], failed="DomainError: 일시 오류")

    assert check_case({"turns": [turn]}, expectation).verdict is Verdict.NOT_APPLIED


def test_실패로_기록된_줄은_턴이_있어도_통과로_세지_않는다() -> None:
    expectation = build_expectation({"turn": 1, "ordered_tools": ["notes.read"]})
    row = {"ok": False, "error": "TimeoutError: ", "turns": [_turn(["notes.read"])]}

    assert check_case(row, expectation).verdict is Verdict.NOT_APPLIED


# --- 미적용 사유


_ORDERED = {"turn": 1, "ordered_tools": ["notes.read"]}


def test_기대가_없으면_기대가_없다는_사유를_남긴다() -> None:
    assert check_case({"turns": [_turn()]}, None).reason == "케이스에 대조할 기대가 없습니다"


def test_턴_기록이_없으면_턴이_없다는_사유를_남긴다() -> None:
    verdict = check_case({}, build_expectation(_ORDERED))

    assert verdict.reason == "실행 기록에 턴이 없습니다"


def test_실패로_기록된_줄은_실패_내용을_사유로_남긴다() -> None:
    row = {"ok": False, "error": "TimeoutError: 시간 초과", "turns": [_turn()]}

    verdict = check_case(row, build_expectation(_ORDERED))

    assert verdict.reason == "실행이 실패했습니다: TimeoutError: 시간 초과"


def test_실패한_턴은_몇_번째_턴의_실패_내용을_사유로_남긴다() -> None:
    turns = [_turn(), _turn(failed="DomainError: 일시 오류")]

    verdict = check_case({"turns": turns}, build_expectation(_ORDERED))

    assert verdict.reason == "2턴 실행이 실패했습니다: DomainError: 일시 오류"


def test_대조한_케이스는_사유를_비운다() -> None:
    assert _check(_ORDERED, _turn(["notes.read"])).reason == ""

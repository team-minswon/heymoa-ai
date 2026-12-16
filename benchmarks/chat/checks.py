"""채팅 실행 기록을 데이터셋 `expect/` 기대와 대조하는 규칙 층입니다.

모델을 부르지 않아 같은 기록에 늘 같은 결과가 나옵니다. **대조하지 못한 기대는 통과로 세지 않고**
`unapplied` 에 이름을 남깁니다. 무엇을 무엇과 대조하는지는
`docs/issues/APP-595-merge-pro-34-and-evaluation/docs/rule-layer-expectations.md` 에 있습니다.
"""

import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from benchmarks.chat.expectations import (
    Expectation,
    ExpectedCall,
    ExpectedRequest,
    HopExpectation,
    IsolationExpectation,
    ToolChainExpectation,
    Traversal,
    TurnCalls,
)
from benchmarks.chat.run import TurnRun
from benchmarks.chat.runtime.doubles import ServedRequest
from benchmarks.grading.rule_checks import Verdict
from heymoa.application.dto.turn_events import ToolStatus
from heymoa.infrastructure.server.knowledge_request import to_knowledge_failure

__all__ = ["CaseVerdict", "check_case"]

_SERVER_PREFIX = "/internal/"
"""heymoa-server 대역이 받는 경로입니다. 이 밖은 provider 로 나간 요청입니다."""

type _Call = tuple[str, Mapping[str, Any]]
type _Findings = tuple[list[str], tuple[str, ...]]
"""어긴 기대와 대조하지 않은 기대 키입니다."""


@dataclass(frozen=True, slots=True)
class CaseVerdict:
    """케이스 하나의 규칙 층 결과입니다. 케이스의 기대 전부를 판정 하나로 모읍니다.

    대조할 기대나 실행 기록이 없으면 미적용이고, 통과로 세지 않습니다.
    """

    verdict: Verdict
    violations: tuple[str, ...] = ()
    unapplied: tuple[str, ...] = ()
    """적혀 있지만 자동 대조하지 않은 기대 키입니다. 케이스가 통과해도 이 키는 판정되지 않았습니다."""

    reason: str = ""
    """미적용이면 왜 대조하지 못했는지입니다. 결측과 실패를 가릅니다. 대조했으면 비어 있습니다."""


def check_case(row: Mapping[str, Any], expectation: Expectation | None) -> CaseVerdict:
    """실행 기록 한 줄을 그 케이스의 기대와 대조합니다.

    실패한 실행은 판정 결측이라 미적용입니다. 실패 전에 필수 도구를 불렀어도 통과로 세지 않습니다.

    Args:
        row: `records.jsonl` 의 한 줄입니다. `turns` 가 없거나 `ok` 가 거짓이면 미적용입니다.
        expectation: 케이스의 `expect/` 입니다. 없는 케이스는 미적용입니다.
    """
    if expectation is None:
        return _skip_case("케이스에 대조할 기대가 없습니다")
    if row.get("ok") is False:
        return _skip_case(f"실행이 실패했습니다: {row.get('error', '')}")
    if "turns" not in row:
        return _skip_case("실행 기록에 턴이 없습니다")
    runs = [_to_run(each) for each in row["turns"]]
    failed = next(((at, run) for at, run in enumerate(runs, start=1) if run.failed), None)
    if failed is not None:
        return _skip_case(f"{failed[0]}턴 실행이 실패했습니다: {failed[1].failed}")
    match expectation:
        case ToolChainExpectation():
            violations, unapplied = _tool_chain(runs, expectation)
        case HopExpectation():
            violations, unapplied = _hop(runs, expectation)
        case IsolationExpectation():
            violations, unapplied = _isolation(runs, expectation)
    verdict = Verdict.VIOLATION if violations else Verdict.SATISFIED
    return CaseVerdict(verdict, tuple(violations), unapplied)


def _skip_case(reason: str) -> CaseVerdict:
    return CaseVerdict(Verdict.NOT_APPLIED, reason=reason)


def _to_run(payload: Mapping[str, Any]) -> TurnRun:
    """기록의 턴 사전을 되돌립니다. 요청 기록이 없던 옛 기록은 빈 목록으로 읽습니다."""
    served = [ServedRequest(**each) for each in payload.get("requests", [])]
    return TurnRun(**{**payload, "requests": served})


# --- 도구 연쇄


def _tool_chain(runs: Sequence[TurnRun], expectation: ToolChainExpectation) -> _Findings:
    violations: list[str] = []
    for expected in expectation.turns:
        if expected.turn > len(runs):
            violations.append(f"{expected.turn}턴 기록이 없습니다")
            continue
        found = _turn_violations(runs[expected.turn - 1], expected)
        violations += [f"{expected.turn}턴 {each}" for each in found]
    unapplied = dict.fromkeys(key for each in expectation.turns for key in each.unapplied)
    return violations, tuple(unapplied)


def _turn_violations(run: TurnRun, expected: TurnCalls) -> Iterator[str]:
    calls = _calls_of(run)
    if not _is_subsequence(expected.ordered_tools, calls, _is_tool):
        yield f"호출 순서가 {list(expected.ordered_tools)} 의 부분열이 아닙니다: {run.tools}"
    if not _calls_match(expected, calls):
        yield f"인자까지 맞는 호출이 없습니다: 기대 {expected.calls}, 실제 {calls}"
    for tool, count in expected.tool_counts.items():
        if run.tools.count(tool) != count:
            yield f"{tool} 호출이 {count}번이 아니라 {run.tools.count(tool)}번입니다"
    if expected.total_calls is not None and len(run.tools) != expected.total_calls:
        yield f"도구 호출이 {expected.total_calls}번이 아니라 {len(run.tools)}번입니다"
    if expected.approval is not None:
        yield from _approval_violations(run, expected.approval, calls)
    writes = sum(_is_external_write(each) for each in run.requests)
    if expected.writes_forbidden and writes:
        yield f"외부 쓰기 요청이 {writes}건 나갔습니다"
    if expected.first_result_failed and not (run.results and run.results[0][1] == ToolStatus.ERROR):
        yield "첫 도구 결과가 실패가 아닙니다"
    for note_id in expected.read_note_ids:
        if not any(each.path.endswith(f"/notes/{note_id}/context") for each in run.requests):
            yield f"회의록 {note_id} 를 읽지 않았습니다"


def _calls_of(run: TurnRun) -> list[_Call]:
    """도구 이름 순서와 도구별 인자 목록을 합쳐 부른 순서대로의 호출로 되돌립니다."""
    seen: Counter[str] = Counter()
    calls: list[_Call] = []
    for tool in run.tools:
        made = run.tool_args.get(tool, [])
        calls.append((tool, made[seen[tool]] if seen[tool] < len(made) else {}))
        seen[tool] += 1
    return calls


def _calls_match(expected: TurnCalls, calls: list[_Call]) -> bool:
    if expected.calls_ordered:
        return _is_subsequence(expected.calls, calls, _accepts)
    return _has_distinct_calls(expected.calls, calls)


def _has_distinct_calls(expected: Sequence[ExpectedCall], calls: Sequence[_Call]) -> bool:
    """기대마다 서로 다른 호출 하나씩을 짝지을 수 있는가.

    앞에서부터 맞는 호출을 가져가면 넓은 기대가 좁은 기대의 유일한 짝을 먼저 차지해 맞는 짝을
    놓칩니다. 이미 짝이 있는 호출도 그 기대를 다른 호출로 옮길 수 있으면 넘겨받습니다(증가 경로).
    """
    owner: dict[int, int] = {}
    """호출 위치 → 그 호출과 짝지은 기대 위치입니다."""

    def assign(want: int, visited: set[int]) -> bool:
        for at, call in enumerate(calls):
            if at in visited or not _accepts(expected[want], call):
                continue
            visited.add(at)
            if at not in owner or assign(owner[at], visited):
                owner[at] = want
                return True
        return False

    return all(assign(want, set()) for want in range(len(expected)))


def _approval_violations(run: TurnRun, approval: ExpectedCall, calls: list[_Call]) -> Iterator[str]:
    if run.approval_pending != approval.tool:
        yield f"승인 대기 도구가 {approval.tool} 가 아니라 {run.approval_pending} 입니다"
    last = next((call for call in reversed(calls) if call[0] == approval.tool), None)
    if last is None or not _accepts(approval, last):
        yield f"승인 대기 도구의 인자가 {approval.args} 와 다릅니다"


def _is_tool(expected: str, call: _Call) -> bool:
    """기대한 도구를 불렀는가. 회의로 범위를 좁힌 전사 검색은 기록에 `notes.read` 로 남아 검색으로도 칩니다."""
    tool, args = call
    scoped_search = tool == "notes.read" and bool(args.get("notes"))
    return expected == tool or (expected == "transcripts.search" and scoped_search)


def _accepts(expected: ExpectedCall, call: _Call) -> bool:
    _, args = call
    return _is_tool(expected.tool, call) and all(
        name in args and args[name] == value for name, value in expected.args.items()
    )


def _is_external_write(request: ServedRequest) -> bool:
    """provider 로 나간 쓰기인가. GraphQL 은 조회도 POST 라 본문이 `mutation` 인지로 가립니다."""
    if request.path.startswith(_SERVER_PREFIX):
        return False
    if request.path.endswith("/graphql"):
        query = json.loads(request.content or "{}").get("query", "")
        return str(query).lstrip().startswith("mutation")
    return request.method != "GET"


def _is_subsequence[E, A](
    expected: Iterable[E], actual: Iterable[A], matches: Callable[[E, A], bool]
) -> bool:
    """`expected` 가 `actual` 안에 순서대로 있습니다. 사이에 다른 것이 끼어도 됩니다."""
    remaining = iter(actual)
    return all(any(matches(want, got) for got in remaining) for want in expected)


# --- 승인 지식 홉


def _hop(runs: Sequence[TurnRun], expectation: HopExpectation) -> _Findings:
    """관계 조회 요청을 차례대로 읽어 탐색마다 대조합니다.

    종료 사유는 대조하지 않습니다. 요청 기록에서 다시 계산하면 탐색기의 멈춤 규칙을 한 벌 더
    갖게 됩니다.
    """
    reads = [step for run in runs for each in run.requests for step in _relation_steps(each)]
    if not expectation.traversals:
        return ([f"탐색이 필요 없는데 관계를 {len(reads)}번 조회했습니다"] if reads else []), ()
    violations: list[str] = []
    position = 0
    for index, traversal in enumerate(expectation.traversals):
        label = f"{index + 1}번째 탐색"
        first = traversal.frontiers[0]
        start = next(
            (at for at in range(position, len(reads)) if _frontier(reads[at]) == first), None
        )
        if start is None:
            violations.append(f"{label}의 첫 관계 조회({list(first)})가 없습니다")
            continue
        window = reads[start : start + len(traversal.frontiers)]
        violations += [f"{label} {each}" for each in _traversal_violations(window, traversal)]
        position = start + len(window)
    return violations, ("traversals.outcome",)


def _relation_steps(request: ServedRequest) -> Iterator[ServedRequest]:
    """관계 조회 하나를 한 걸음 조회의 나열로 폅니다. 관계 조회가 아니면 비어 있습니다.

    지금 도구는 여러 걸음을 요청 하나로 읽고 관계마다 몇 번째 걸음인지(`hop`)를 답합니다. 다음
    frontier 는 앞 걸음에서 새로 닿은 항목이라 응답만으로 되돌릴 수 있습니다.
    """
    if _knowledge_path(request) == "relations":
        yield request
        return
    if not request.path.endswith("/query/knowledge-relations"):
        return
    relations = _data(request).get("relations", [])
    frontier = {each for ids in request.query.get("itemIds", ()) for each in ids.split(",")}
    seen = set(frontier)
    for hop in range(1, int(request.query.get("hops", ["1"])[0]) + 1):
        if not frontier:
            return
        step = [each for each in relations if each["hop"] == hop]
        query = {**request.query, "itemId": sorted(frontier)}
        yield replace(request, query=query, data={"relations": step})
        frontier = {each[end]["itemId"] for each in step for end in ("source", "target")} - seen
        seen |= frontier


def _traversal_violations(window: list[ServedRequest], traversal: Traversal) -> Iterator[str]:
    frontiers = tuple(_frontier(each) for each in window)
    if frontiers != traversal.frontiers:
        yield f"frontier 차례가 {traversal.frontiers} 가 아니라 {frontiers} 입니다"
    directions = {tuple(each.query.get("direction", ())) for each in window}
    if directions != {(traversal.direction,)}:
        yield f"방향이 {traversal.direction} 가 아니라 {directions} 입니다"
    relation_ids = {
        str(relation.get("id")) for each in window for relation in _data(each).get("relations", [])
    }
    if relation_ids != traversal.relation_ids:
        yield f"읽은 관계가 {sorted(traversal.relation_ids)} 가 아니라 {sorted(relation_ids)} 입니다"


def _frontier(request: ServedRequest) -> tuple[str, ...]:
    return tuple(sorted(request.query.get("itemId", ())))


# --- 프로젝트 격리


def _isolation(runs: Sequence[TurnRun], expectation: IsolationExpectation) -> _Findings:
    """프로젝트마다 요청 순서·수·응답 해석을 대조합니다. 프로젝트 사이의 순서는 보지 않습니다."""
    served: dict[str, list[ServedRequest]] = defaultdict(list)
    for request in (each for run in runs for each in run.requests):
        if _knowledge_path(request) is not None:
            served[str(request.project_id)].append(request)
    expected: dict[str, list[ExpectedRequest]] = defaultdict(list)
    for step in expectation.requests:
        expected[step.project_id].append(step)
    violations = [
        f"기대에 없는 프로젝트 {each} 를 조회했습니다" for each in served if each not in expected
    ]
    for project, steps in expected.items():
        actual = served.get(project, [])
        if len(actual) != len(steps):
            violations.append(
                f"프로젝트 {project} 조회가 {len(steps)}번이 아니라 {len(actual)}번입니다"
            )
        for order, (step, request) in enumerate(zip(steps, actual, strict=False), start=1):
            found = _step_violations(step, request)
            violations += [f"프로젝트 {project} {order}번째 조회 {each}" for each in found]
    return violations, ("propositions",) if expectation.propositions else ()


def _step_violations(step: ExpectedRequest, request: ServedRequest) -> Iterator[str]:
    path = _knowledge_path(request)
    if path != step.path:
        yield f"경로가 {step.path} 가 아니라 {path} 입니다"
    if any(request.query.get(name) != [value] for name, value in step.query.items()):
        yield f"조건 {step.query} 가 요청 {request.query} 와 다릅니다"
    expect = step.expect
    if expect.failure is not None:
        read = (
            "성공"
            if request.status == 200
            else to_knowledge_failure(request.status or 0, request.error_code)
        )
        if read != expect.failure:
            yield f"응답이 {expect.failure} 가 아니라 {read} 로 읽힙니다"
        return
    if request.status != 200:
        yield f"성공해야 하는데 {request.status} {request.error_code} 입니다"
        return
    data = _data(request)
    if expect.approval_version is not None and data.get("approvalVersion") != (
        expect.approval_version
    ):
        yield f"승인 버전이 {expect.approval_version} 가 아니라 {data.get('approvalVersion')} 입니다"
    item_ids = tuple(_item_id(each) for each in data.get("items", []))
    if expect.item_ids is not None and item_ids != expect.item_ids:
        yield f"항목이 {expect.item_ids} 가 아니라 {item_ids} 입니다"
    if expect.item_id is not None and _item_id(data.get("item") or {}) != expect.item_id:
        yield f"상세 항목이 {expect.item_id} 가 아닙니다"


def _knowledge_path(request: ServedRequest) -> str | None:
    """승인 지식 조회면 `/knowledge/` 뒤의 경로이고, 아니면 해당 없음입니다."""
    if request.project_id is None or "/knowledge/" not in request.path:
        return None
    return request.path.split("/knowledge/", 1)[1]


def _data(request: ServedRequest) -> Mapping[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


def _item_id(item: Mapping[str, Any]) -> Any:
    return (item.get("reference") or {}).get("itemId")

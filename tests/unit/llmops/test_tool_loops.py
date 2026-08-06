"""도구를 여러 번 돈 턴을 무엇 때문에 느렸는지로 가릅니다 (APP-365).

분류가 틀리면 이 이슈가 엉뚱한 것을 줄입니다. 그래서 우선순위와 0으로 나누는 자리,
조회가 실패한 trace를 표에서 빼지 않는 것까지 여기서 봅니다.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import scripts.analyze_tool_loops as loops

BASE = datetime(2026, 8, 4, 2, 0, 0, tzinfo=UTC)


def _obs(
    kind: str,
    start: float,
    end: float,
    *,
    name: str = "t",
    args: Any = None,
    model: str | None = None,
) -> dict[str, Any]:
    """`start`와 `end`는 턴 시작으로부터의 초입니다."""
    return {
        "type": kind,
        "name": name,
        "startTime": _at(start),
        "endTime": _at(end),
        "input": args,
        "model": model,
    }


def _at(offset: float) -> str:
    return (BASE + timedelta(seconds=offset)).isoformat().replace("+00:00", "Z")


class _Client:
    """호출을 순서대로 돌려주는 가짜 Langfuse입니다."""

    def __init__(self, *responses: tuple[int, Any]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.calls += 1
        status, payload = self._responses[min(self.calls - 1, len(self._responses) - 1)]
        return _Response(status, payload)


class _Response:
    def __init__(self, status: int, payload: Any) -> None:
        self.status_code = status
        self._payload = payload

    def json(self) -> Any:
        return self._payload


def _measure(observations: list[dict[str, Any]], total_s: float = 100.0) -> loops.Loop:
    return loops.measure("t1", total_s=total_s, tools=3, observations=observations)


def test_긴_공백은_반복보다_먼저_승인_대기로_센다() -> None:
    """승인을 기다린 시간은 도구 루프가 아닙니다. 그것부터 떼지 않으면 나머지가 다 흔들립니다."""
    same = {"q": "회의"}
    loop = _measure(
        [
            _obs("TOOL", 0, 1, args=same),
            _obs("TOOL", 1, 2, args=same),
            _obs("GENERATION", 62, 63),
        ],
        total_s=400.0,
    )

    assert loops.classify(loop) == loops.APPROVAL_WAIT


def test_모델_호출이_대부분이면_모델_호출_느림이다() -> None:
    loop = _measure([_obs("GENERATION", 0, 90)], total_s=100.0)

    assert loops.classify(loop) == loops.SLOW_MODEL


def test_도구가_절반이면_모델_비율이_높아도_도구_실행_느림이다() -> None:
    """도구가 진짜 느린 턴을 모델 탓으로 적으면 줄일 것을 잘못 고릅니다."""
    loop = _measure([_obs("TOOL", 0, 50), _obs("GENERATION", 0, 60)], total_s=100.0)

    assert loops.classify(loop) == loops.SLOW_TOOLS


def test_총_소요가_0이면_미분류다() -> None:
    """0으로 나누지 않습니다. 비율을 못 내는 행은 분류하지 않습니다."""
    loop = _measure([_obs("GENERATION", 0, 1)], total_s=0.0)

    assert loops.classify(loop) == loops.UNCLASSIFIED


def test_같은_이름_다른_인자는_반복이_아니다() -> None:
    loop = _measure(
        [
            _obs("TOOL", 0, 1, name="search", args={"q": "회의"}),
            _obs("TOOL", 1, 2, name="search", args={"q": "일정"}),
        ]
    )

    assert loop.repeats == 0


def test_인자_키_순서만_다르면_반복이다() -> None:
    loop = _measure(
        [
            _obs("TOOL", 0, 1, name="search", args={"a": 1, "b": 2}),
            _obs("TOOL", 1, 2, name="search", args={"b": 2, "a": 1}),
        ]
    )

    assert loop.repeats == 1


def test_관측이_겹쳐_있으면_공백이_아니다() -> None:
    """부모 구간이 자식을 덮습니다. 겹친 것을 공백으로 세면 승인 대기가 부풀려집니다."""
    loop = _measure([_obs("GENERATION", 0, 50), _obs("GENERATION", 10, 20)], total_s=100.0)

    assert loop.gap_s == 0.0


def test_관측이_없는_trace는_조회_실패_행이_된다() -> None:
    """조용히 빼면 분모가 줄어 분류 비율이 거짓말을 합니다."""
    client = _Client((200, {"data": []}))

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert [row.category for row in rows] == [loops.FETCH_FAILED]


def test_429가_두_번이면_재시도_뒤_조회_실패다() -> None:
    client = _Client((429, {}))

    loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert client.calls == 2


def test_429가_두_번이어도_프로세스가_안_죽는다() -> None:
    client = _Client((429, {}))

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].category == loops.FETCH_FAILED


def test_한_trace가_터져도_남은_trace를_계속_본다() -> None:
    """한 건의 실패가 전수 조회를 끊으면 표가 통째로 안 나옵니다."""
    client = _Client((500, {}), (500, {}), (200, {"data": [_obs("GENERATION", 0, 90)]}))

    rows = loops.collect(client, [("t1", 100.0, 3), ("t2", 100.0, 3)], sleep=lambda _s: None)

    assert [row.category for row in rows] == [loops.FETCH_FAILED, loops.SLOW_MODEL]


def test_조회_실패가_많으면_실패로_판정한다() -> None:
    """실패한 조사를 종료 코드 0으로 내면 표를 그대로 믿게 됩니다."""
    rows = [
        loops.Loop(trace_id="t1", total_s=0.0, tools=0, category=loops.FETCH_FAILED),
        loops.Loop(trace_id="t2", total_s=1.0, tools=1, category=loops.SLOW_MODEL),
    ]

    assert loops.too_many_failures(rows) is True


def test_조회_실패가_적으면_통과다() -> None:
    rows = [
        loops.Loop(trace_id=f"t{n}", total_s=1.0, tools=1, category=loops.SLOW_MODEL)
        for n in range(9)
    ]
    rows.append(loops.Loop(trace_id="t9", total_s=0.0, tools=0, category=loops.FETCH_FAILED))

    assert loops.too_many_failures(rows) is False


def test_분석_trace는_후보에서_뺀다() -> None:
    """분석 배치는 전사를 섹션별로 도는 것이라 원래 깁니다. 이 이슈는 채팅 턴만 봅니다."""
    scores = [
        {"traceId": "a", "value": 4, "trace": {"tags": ["analysis"]}},
        {"traceId": "b", "value": 4, "trace": {"tags": []}},
    ]

    assert loops.chat_candidates(scores, min_tools=2) == {"b": 4}


def test_도구가_적은_turn은_후보에서_뺀다() -> None:
    scores = [{"traceId": "b", "value": 1, "trace": {"tags": []}}]

    assert loops.chat_candidates(scores, min_tools=2) == {}

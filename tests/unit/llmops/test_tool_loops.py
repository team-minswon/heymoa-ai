"""도구를 여러 번 돈 턴을 무엇 때문에 느렸는지로 가릅니다 (APP-365).

분류가 틀리면 이 이슈가 엉뚱한 것을 줄입니다. 그래서 우선순위와 0으로 나누는 자리,
조회가 실패한 trace를 표에서 빼지 않는 것까지 여기서 봅니다.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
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
        # 한도에 걸린 응답만 얼마나 쉬라고 알려줍니다. 나머지는 안 알려줍니다.
        self.headers = {"retry-after": "7"} if status == 429 else {}

    def json(self) -> Any:
        return self._payload


class _Pages(_Client):
    """무엇을 어느 쪽으로 청했나까지 받아 적습니다."""

    def __init__(self, *responses: tuple[int, Any]) -> None:
        super().__init__(*responses)
        self.params: list[dict[str, Any]] = []

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.params.append(dict(params or {}))
        return super().get(path, params)


class _Recorder:
    """점수 조회가 무엇을 실어 보냈나만 받아 적습니다."""

    def __init__(self) -> None:
        self.params: list[dict[str, Any]] = []

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.params.append(dict(params or {}))
        return _Response(200, {"data": [], "meta": {"totalPages": 1}})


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


def test_관측이_여러_쪽이면_끝까지_받는다() -> None:
    """한 쪽만 읽고 끝내면 뒤쪽 모델 호출이 빠져 층 분해가 통째로 작아집니다."""
    client = _Client(
        (200, {"data": [_obs("GENERATION", 0, 30)], "meta": {"totalPages": 2}}),
        (200, {"data": [_obs("GENERATION", 30, 90)], "meta": {"totalPages": 2}}),
    )

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].gen_n == 2


def test_뒷쪽을_못_받으면_반쪽_표로_안_낸다() -> None:
    """받은 데까지로 분류하면 그 trace가 「모델이 빠르다」로 남습니다."""
    client = _Client(
        (200, {"data": [_obs("GENERATION", 0, 30)], "meta": {"totalPages": 2}}),
        (500, {}),
    )

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].category == loops.FETCH_FAILED


def test_둘째_쪽은_쪽_번호를_실어_청한다() -> None:
    """번호를 안 실으면 같은 쪽을 두 번 받아 관측이 두 벌이 됩니다."""
    client = _Pages(
        (200, {"data": [_obs("GENERATION", 0, 30)], "meta": {"totalPages": 2}}),
        (200, {"data": [_obs("GENERATION", 30, 90)], "meta": {"totalPages": 2}}),
    )

    loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert client.params[1]["page"] == 2


def test_쪽_수를_안_알려주면_한_쪽만_받는다() -> None:
    """`meta`가 없는 응답에서 끝을 못 정하면 같은 쪽을 영원히 다시 받습니다."""
    client = _Pages((200, {"data": [_obs("GENERATION", 0, 30)]}))

    loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert len(client.params) == 1


def test_본문이_사전이_아니면_조회_실패다() -> None:
    """모양이 다른 응답을 성공으로 세면 관측 0건짜리 trace가 「빠른 턴」이 됩니다."""
    client = _Client((200, [{"type": "GENERATION"}]))

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].category == loops.FETCH_FAILED


def test_뒷쪽이_한도에_걸려도_다시_청해_받는다() -> None:
    """뒷쪽에 재시도가 없으면 긴 trace는 429 한 번에 통째로 조회 실패가 됩니다."""
    client = _Client(
        (200, {"data": [_obs("GENERATION", 0, 30)], "meta": {"totalPages": 2}}),
        (429, {}),
        (200, {"data": [_obs("GENERATION", 30, 90)], "meta": {"totalPages": 2}}),
    )

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].gen_n == 2


def test_첫_쪽이_비어도_뒷쪽이_있으면_받는다() -> None:
    """빈 쪽에서 곧장 올리면 뒤에 있는 관측을 못 보고 조회 실패로 적습니다."""
    client = _Client(
        (200, {"data": [], "meta": {"totalPages": 2}}),
        (200, {"data": [_obs("GENERATION", 0, 90)], "meta": {"totalPages": 2}}),
    )

    rows = loops.collect(client, [("t1", 100.0, 3)], sleep=lambda _s: None)

    assert rows[0].gen_n == 1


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


def test_한_건도_못_받았으면_실패로_본다() -> None:
    """빈 표를 종료 코드 0으로 내면 "그런 턴이 없었다"로 읽힙니다."""
    assert loops.too_many_failures([]) is True


def test_조회에_실패한_trace도_표에_남는다() -> None:
    """행이 사라지면 표를 읽는 사람이 실패가 있었다는 것 자체를 모릅니다."""
    rows = [loops.Loop(trace_id="abcdef12", total_s=0.0, tools=0, category=loops.FETCH_FAILED)]

    assert loops.FETCH_FAILED in loops.table(rows)


def test_서버가_알려준_만큼_쉬고_재시도한다() -> None:
    """분당 한도가 정해져 있습니다. 우리 기본값으로 밀어붙이면 그 뒤가 전부 429입니다."""
    rested: list[float] = []
    client = _Client((429, {}))

    loops.collect(client, [("t1", 100.0, 3)], sleep=rested.append)

    assert 7.0 in rested


def test_알려주지_않으면_기본_간격만큼_쉰다() -> None:
    client = _Client((503, {}))

    rested: list[float] = []
    loops.collect(client, [("t1", 100.0, 3)], sleep=rested.append)

    assert loops.PAUSE_SECONDS in rested


def test_latency만_있는_관측도_시간으로_센다() -> None:
    """Langfuse가 실제로 주는 모양입니다. 못 읽으면 모든 층이 0이 되어 전부 미분류가 됩니다."""
    loop = _measure([{"type": "GENERATION", "name": "call", "latency": 90.0}], total_s=100.0)

    assert loop.gen_s == 90.0


def test_점수_한_쪽을_못_받으면_올린다() -> None:
    """받은 데까지로 표를 내면 분모가 조용히 줄어 분류 비율이 거짓말을 합니다."""
    reader = _Client(
        (200, {"data": [{"traceId": "a", "value": 4}], "meta": {"totalPages": 2}}),
        (500, {}),
    )

    with pytest.raises(loops.UnavailableError):
        loops._scores(reader, loops.ROUNDTRIPS, since=None, sleep=lambda _s: None)  # type: ignore[arg-type]


def test_점수_조회도_429를_한_번_재시도한다() -> None:
    """관측만 재시도하면 점수 조회가 한도에 걸리는 순간 조사가 통째로 죽습니다."""
    reader = _Client(
        (429, {}),
        (200, {"data": [{"traceId": "a", "value": 4}], "meta": {"totalPages": 1}}),
    )

    rows = loops._scores(reader, loops.ROUNDTRIPS, since=None, sleep=lambda _s: None)  # type: ignore[arg-type]

    assert rows == [{"traceId": "a", "value": 4}]


def test_점수_조회의_재시도는_서버가_말한_만큼_쉰다() -> None:
    """기본 간격으로 바로 다시 치면 같은 한도에 또 걸립니다."""
    reader = _Client(
        (429, {}),
        (200, {"data": [], "meta": {"totalPages": 1}}),
    )
    slept: list[float] = []

    loops._scores(reader, loops.ROUNDTRIPS, since=None, sleep=slept.append)  # type: ignore[arg-type]

    assert slept == [7.0]


def test_점수_페이지_사이에도_쉰다() -> None:
    """쉬지 않고 다음 쪽을 청하면 뒤쪽이 전부 429가 됩니다."""
    reader = _Client(
        (200, {"data": [{"traceId": "a"}], "meta": {"totalPages": 2}}),
        (200, {"data": [{"traceId": "b"}], "meta": {"totalPages": 2}}),
    )
    slept: list[float] = []

    loops._scores(reader, loops.ROUNDTRIPS, since=None, sleep=slept.append)  # type: ignore[arg-type]

    assert slept == [loops.PAUSE_SECONDS]


def test_날짜만_줘도_시각까지_채워_보낸다() -> None:
    """날짜만 보내면 API가 400을 냅니다. 그러면 조회가 통째로 안 됩니다."""
    reader = _Recorder()

    loops._scores(reader, loops.ROUNDTRIPS, since="2026-07-01")  # type: ignore[arg-type]

    assert reader.params[0]["fromTimestamp"] == "2026-07-01T00:00:00Z"


def test_공백이_문턱과_같으면_승인_대기다() -> None:
    """문턱을 `>`로 쓰면 정확히 30초짜리 공백이 도구 루프로 세집니다."""
    loop = _measure(
        [_obs("GENERATION", 0, 1), _obs("GENERATION", 31, 40)],
        total_s=100.0,
    )

    assert loops.classify(loop) == loops.APPROVAL_WAIT


def test_공백이_문턱보다_짧으면_승인_대기가_아니다() -> None:
    """짧은 공백까지 승인으로 세면 도구 루프가 통째로 표에서 빠집니다."""
    loop = _measure(
        [_obs("GENERATION", 0, 1), _obs("GENERATION", 30, 90)],
        total_s=100.0,
    )

    assert loops.classify(loop) != loops.APPROVAL_WAIT


def test_도구_비율이_문턱과_같으면_도구_실행_느림이다() -> None:
    loop = _measure([_obs("TOOL", 0, 30), _obs("GENERATION", 30, 40)], total_s=100.0)

    assert loops.classify(loop) == loops.SLOW_TOOLS


def test_어느_문턱도_못_넘으면_미분류다() -> None:
    """남는 것을 모델 탓으로 적으면 줄일 것을 잘못 고릅니다."""
    loop = _measure([_obs("TOOL", 0, 20), _obs("GENERATION", 20, 60)], total_s=100.0)

    assert loops.classify(loop) == loops.UNCLASSIFIED


def test_같은_호출_셋이면_반복이_둘이다() -> None:
    """첫 호출은 반복이 아닙니다. 셋을 1로 세면 헛돈 왕복이 줄어 보입니다."""
    same = {"q": "회의"}
    loop = _measure(
        [
            _obs("TOOL", 0, 1, name="search", args=same),
            _obs("TOOL", 1, 2, name="search", args=same),
            _obs("TOOL", 2, 3, name="search", args=same),
        ]
    )

    assert loop.repeats == 2

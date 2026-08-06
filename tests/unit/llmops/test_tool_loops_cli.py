"""실측 스크립트를 명령으로 돌렸을 때 종료 코드가 사실을 말하나 (APP-365).

분류 규칙은 `test_tool_loops.py`가 봅니다. 여기는 **표를 못 믿을 때 0을 내지 않는가**만
봅니다. 이 스크립트의 결과가 이슈의 결론이 되므로, 반쪽짜리 표가 성공으로 나가면
그 위에 얹힌 판단이 통째로 틀립니다.

HTTP는 `httpx.MockTransport`로 세웁니다. `_Reader`부터 `main`까지 실제 코드 경로를
그대로 탑니다.
"""

import sys
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import scripts.analyze_tool_loops as loops

TRACE = "trace-1"
SCORES = "/api/public/v2/scores"

type Handler = Callable[[httpx.Request], httpx.Response]


def _score_page(name: str) -> dict[str, Any]:
    """`tool_roundtrips`는 도구 수를, `total_seconds`는 총 소요를 냅니다."""
    value: Any = 4 if name == loops.ROUNDTRIPS else 100.0
    return {
        "data": [{"traceId": TRACE, "value": value, "trace": {"tags": []}}],
        "meta": {"totalPages": 1},
    }


def _serving(observations: httpx.Response) -> Handler:
    """점수는 늘 정상으로 주고, 관측만 주어진 응답으로 답합니다."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == SCORES:
            return httpx.Response(200, json=_score_page(str(request.url.params.get("name"))))
        return observations

    return handle


def _run(monkeypatch: pytest.MonkeyPatch, handle: Handler, *arguments: str) -> int:
    """키와 인자를 채우고 `main`을 한 번 돌립니다. 쉬는 시간은 0으로 둡니다."""
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setattr(loops, "PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(sys, "argv", ["analyze_tool_loops", *arguments])
    build = httpx.Client
    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(httpx, "Client", lambda **_kwargs: build(transport=transport))
    return loops.main()


def _measured() -> httpx.Response:
    return httpx.Response(
        200, json={"data": [{"type": "GENERATION", "name": "call", "latency": 90.0}]}
    )


def _unavailable() -> httpx.Response:
    return httpx.Response(500, json={})


def test_다_받았으면_0을_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, _serving(_measured())) == 0


def test_표에_그_trace가_실린다(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """종료 코드만 맞고 표가 비면 아무것도 안 알려준 것입니다."""
    _run(monkeypatch, _serving(_measured()))

    assert TRACE[:8] in capsys.readouterr().out


def test_관측을_못_받으면_0을_안_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """실패한 조사를 성공으로 내면 반쪽 표를 그대로 믿게 됩니다."""
    assert _run(monkeypatch, _serving(_unavailable())) == 1


def test_관측을_못_받아도_그_trace가_표에_남는다(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """행을 빼면 분모가 줄어 "그 기간에 그런 턴이 적었다"로 읽힙니다."""
    _run(monkeypatch, _serving(_unavailable()))

    assert loops.FETCH_FAILED in capsys.readouterr().out


def test_조건에_맞는_trace가_없으면_0을_안_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """빈 결과는 성공이 아닙니다. 조회가 안 된 것과 구분이 안 됩니다."""
    assert _run(monkeypatch, _serving(_measured()), "--min-tools", "9") == 1


def test_점수를_못_받으면_0을_안_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """후보 목록이 반만 오면 그 아래의 모든 비율이 거짓말이 됩니다."""
    assert _run(monkeypatch, lambda _request: httpx.Response(500, json={})) == 1


def test_키가_없으면_아무것도_안_하고_0을_안_낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    """키 없이 돌면 조회가 전부 401입니다. 그것을 표로 내면 안 됩니다."""
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)

    assert loops.main() == 1

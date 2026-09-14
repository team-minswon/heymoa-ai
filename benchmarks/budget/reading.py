"""게이트웨이와 오간 바이트에서 모델과 토큰을 읽습니다.

**SDK 를 거치지 않고 transport 에서 읽습니다.** 모델 클래스를 감싸면 어느 내부 경로가 불리는지
우리가 흉내 내야 하고, 그 흉내가 어긋나면 실험은 통과하는데 비용이 틀립니다.

토큰 이름의 정본은 제품의 `llm/usage.py` 입니다. 여기서는 어느 봉투에 들었는지만 벗깁니다 —
스트리밍이면 SSE 사건마다, 아니면 본문 그대로입니다.
"""

import json
from collections.abc import Iterator, Mapping
from decimal import Decimal
from typing import Any

from heymoa.infrastructure.llm.usage import GatewayUsage, normalize

__all__ = ["read_actual_cost", "read_model", "read_served", "read_usage"]

_DATA = b"data:"
_DONE = b"[DONE]"


def read_model(body: bytes) -> str:
    """요청이 어느 모델을 불렀는지입니다. 못 읽으면 빈 문자열입니다."""
    parsed = _loads(body)
    model = parsed.get("model") if isinstance(parsed, dict) else None
    return model if isinstance(model, str) else ""


def read_served(body: bytes) -> tuple[str, str] | None:
    """응답이 밝힌 실제 모델과 provider 입니다. 둘 다 안 실렸으면 해당 없음이고, 한쪽만 실렸으면 다른 쪽은 빈 문자열입니다.

    게이트웨이는 부른 모델과 다른 곳으로 보낼 수 있어 요청이 아니라 응답에서 읽습니다. 쌍은 사건마다 따로
    읽고 **마지막으로 둘 다 실린 사건의 쌍**을 씁니다 — 다른 사건의 모델과 provider 를 이으면 실제로 없던
    조합이 기록됩니다. 둘 다 실린 사건이 없으면 마지막으로 한쪽이라도 실린 사건의 쌍입니다.
    """
    seen = [pair for pair in map(_served_in, _payloads(body)) if any(pair)]
    complete = [pair for pair in seen if all(pair)]
    return (complete or seen)[-1] if seen else None


def _served_in(payload: Any) -> tuple[str, str]:
    """사건 하나가 밝힌 `(모델, provider)` 입니다. 안 실린 쪽은 빈 문자열입니다."""
    model = provider = ""
    for holder in _holders(payload):
        if isinstance(found := holder.get("model"), str) and found:
            model = found
        if isinstance(found := holder.get("provider"), str) and found:
            provider = found
    return model, provider


def read_usage(body: bytes) -> GatewayUsage | None:
    """응답 하나가 쓴 토큰입니다. 사용량이 안 실렸으면 해당 없음입니다.

    스트리밍은 마지막에 실린 것을 씁니다. 중간 사건에도 누적치를 싣는 공급자가 있어서 앞엣것을
    쓰면 덜 셉니다.
    """
    found = None
    for payload in _payloads(body):
        if (usage := _usage_in(payload)) is not None:
            found = usage
    return normalize(found) if found is not None else None


def read_actual_cost(body: bytes) -> Decimal | None:
    """게이트웨이가 응답의 사용량에 실은 실비(USD)입니다. 안 실렸으면 해당 없음입니다.

    스트리밍은 사용량과 같은 사건의 마지막 값을 씁니다.
    """
    found = None
    for payload in _payloads(body):
        usage = _usage_in(payload)
        cost = usage.get("cost") if usage is not None else None
        if isinstance(cost, int | float) and not isinstance(cost, bool):
            found = cost
    return Decimal(str(found)) if found is not None else None


def _payloads(body: bytes) -> Iterator[Any]:
    """본문에 든 JSON 덩어리입니다. SSE 면 사건마다 하나입니다.

    **본문 전체를 먼저 JSON 으로 읽어 봅니다.** `data:` 가 들어 있나로 가리면 모델이 그 문자열을
    답에 실은 날 응답 하나가 통째로 SSE 로 읽히고 사용량이 사라집니다.
    """
    if (whole := _loads(body)) is not None:
        yield whole
        return
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith(_DATA):
            continue
        payload = stripped[len(_DATA) :].strip()
        if payload != _DONE:
            yield _loads(payload)


def _usage_in(payload: Any) -> Mapping[str, Any] | None:
    for holder in _holders(payload):
        if isinstance(usage := holder.get("usage"), dict):
            return usage
    return None


def _holders(payload: Any) -> Iterator[Mapping[str, Any]]:
    """응답 값이 놓이는 자리 둘입니다. 본문 바로 아래이거나 `response` 안입니다."""
    if not isinstance(payload, dict):
        return
    for holder in (payload, payload.get("response")):
        if isinstance(holder, dict):
            yield holder


def _loads(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None

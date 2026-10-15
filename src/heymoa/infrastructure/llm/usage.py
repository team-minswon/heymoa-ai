"""표면마다 다른 사용량 키를 우리 모양 하나로 접습니다.

게이트웨이의 두 표면과 langchain 이 한 번 더 정규화한 모양까지 셋을 받습니다.
**먼저 맞는 이름 하나를 씁니다** — 여러 이름이 같이 오면 앞의 것이 이깁니다.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["GatewayUsage", "normalize", "response_holders"]

_INPUT = ("input_tokens", "prompt_tokens")
_OUTPUT = ("output_tokens", "completion_tokens")
_INPUT_DETAILS = ("input_tokens_details", "prompt_tokens_details", "input_token_details")
_OUTPUT_DETAILS = ("output_tokens_details", "completion_tokens_details", "output_token_details")
_CACHE_READ = ("cached_tokens", "cache_read")
_CACHE_WRITE = ("cache_write_tokens", "cache_creation")
_REASONING = ("reasoning_tokens", "reasoning")


@dataclass(frozen=True, slots=True)
class GatewayUsage:
    """한 호출이 쓴 토큰입니다. 집계는 이것만 읽습니다."""

    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    output_tokens: int = 0

    unreadable: bool = False
    """값이 놓인 자리에 우리가 아는 이름이 하나도 없었나입니다.

    0 과 "못 읽음" 이 같은 모양이면 로그만 봐서 갈리지 않습니다. 위 토큰은 그대로
    `int` 라, 이것이 켜진 호출의 토큰은 믿을 것이 못 됩니다.
    """


def normalize(usage: Mapping[str, Any] | None) -> GatewayUsage:
    given = usage or {}
    input_details = _first_mapping(given, _INPUT_DETAILS)
    output_details = _first_mapping(given, _OUTPUT_DETAILS)
    return GatewayUsage(
        input_tokens=_first_count(given, _INPUT),
        cache_read_tokens=_first_count(input_details, _CACHE_READ),
        cache_write_tokens=_first_count(input_details, _CACHE_WRITE),
        reasoning_tokens=_first_count(output_details, _REASONING),
        output_tokens=_first_count(given, _OUTPUT),
        unreadable=_unreadable(given, input_details, output_details),
    )


def _unreadable(
    given: Mapping[str, Any],
    input_details: Mapping[str, Any],
    output_details: Mapping[str, Any],
) -> bool:
    """값이 놓인 자리 셋을 각각 봅니다. 사용량 자체가 비면 결손입니다.

    **자리가 아예 비어 있는 것은 결손이 아닙니다** — 캐시를 안 쓴 호출입니다.
    """
    if not given:
        return True
    return (
        _unread(given, _INPUT + _OUTPUT)
        or _unread(input_details, _CACHE_READ + _CACHE_WRITE)
        or _unread(output_details, _REASONING)
    )


def _unread(place: Mapping[str, Any], names: tuple[str, ...]) -> bool:
    return bool(place) and not any(name in place for name in names)


def _first_mapping(given: Mapping[str, Any], names: tuple[str, ...]) -> Mapping[str, Any]:
    """상세가 놓인 자리입니다. 자리가 비면 빈 매핑입니다.

    매핑이 아닌 값이 놓였으면 그 값을 그대로 감싸 돌려줍니다 — 아는 이름이 하나도 없는
    자리로 남아서 결손 판정에 걸립니다.
    """
    for name in names:
        value = given.get(name)
        if value is None:
            continue
        return value if isinstance(value, Mapping) else {name: value}
    return {}


def _first_count(given: Mapping[str, Any], names: tuple[str, ...]) -> int:
    """모르는 값은 0으로 셉니다. 계측이 응답을 받은 뒤에 붙어서, 여기서 터지면 그 응답을 버립니다."""
    for name in names:
        if name in given:
            return _count(given[name])
    return 0


def _count(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def response_holders(payload: Any) -> Iterator[Mapping[str, Any]]:
    """응답 값(`id`·`usage`·`model`)이 놓이는 자리 둘입니다. 본문 바로 아래이거나 `response` 안입니다."""
    if not isinstance(payload, dict):
        return
    for holder in (payload, payload.get("response")):
        if isinstance(holder, dict):
            yield holder

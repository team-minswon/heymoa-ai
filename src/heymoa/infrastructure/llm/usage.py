"""표면마다 다른 사용량 키를 우리 모양 하나로 접습니다.

게이트웨이의 두 표면과 langchain 이 한 번 더 정규화한 모양까지 셋을 받습니다.
**먼저 맞는 이름 하나를 씁니다** — 여러 이름이 같이 오면 앞의 것이 이깁니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["GatewayUsage", "normalize"]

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
    )


def _first_mapping(given: Mapping[str, Any], names: tuple[str, ...]) -> Mapping[str, Any]:
    for name in names:
        value = given.get(name)
        if isinstance(value, Mapping):
            return value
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

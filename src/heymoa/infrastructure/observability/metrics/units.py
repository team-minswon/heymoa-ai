from collections.abc import Mapping
from typing import Any

__all__ = ["cache_tokens", "count", "ms"]


def cache_tokens(details: Any, kind: str) -> int:
    """`input_token_details` 에서 캐시 토큰을 셉니다. **접두사를 무시합니다.**

    langchain-openai 는 `service_tier` 가 `priority` 나 `flex` 면 키에 tier 이름을 붙입니다 —
    `priority_cache_read` · `priority_cache_creation`. live 는 8초 deadline 때문에 `priority`
    를 쓰므로, `cache_read` 를 그대로 찾으면 **언제나 0** 입니다.

    실측에서 정확히 그랬습니다. 캐시가 실제로 걸린 호출의 usage 가 이렇게 왔습니다.

        {'priority_cache_creation': 31, 'priority_cache_read': 1200, 'priority': 34}

    D1 의 `cacheReadTokens: 0` 은 그래서 "안 걸렸다"가 아니라 **읽지 못했다**입니다. 키가
    안 실려서 실제로도 안 걸렸지만, 걸렸더라도 0 으로 보였을 것입니다.

    tier 를 바꾸면 접두사도 바뀌므로 이름으로 찾지 않고 꼬리로 찾습니다.
    """
    if not isinstance(details, Mapping):
        return 0
    return sum(
        count(value)
        for key, value in details.items()
        if isinstance(key, str) and (key == kind or key.endswith(f"_{kind}"))
    )


def count(value: Any) -> int:
    """모르는 값은 0으로 셉니다. 계측이 응답을 받은 뒤에 붙어서, 여기서 터지면 그 응답을 버립니다."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def ms(seconds: float) -> int:
    return round(seconds * 1000)

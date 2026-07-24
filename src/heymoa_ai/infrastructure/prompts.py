"""프롬프트를 런타임에 정합니다.

**키가 곧 스위치입니다** (`tracing.py`와 같은 규칙). Langfuse 키가 없으면 코드 상수를
그대로 씁니다. 키가 있으면 Langfuse에서 당기되, **fallback으로 코드 상수를 함께 넘겨**
Langfuse가 죽어도 챗봇·분석이 살아 있게 합니다 — SDK가 fetch 실패 시 fallback을 돌려줍니다.
"""

from typing import Any, NamedTuple

from langfuse import get_client

from heymoa_ai.infrastructure.config import Settings

__all__ = ["ResolvedPrompt", "resolve_prompt"]


class ResolvedPrompt(NamedTuple):
    """`text`는 렌더에 쓰는 지시문, `langfuse_prompt`는 trace 링크용 프롬프트 client입니다.

    `langfuse_prompt`가 `None`이면 링크할 버전이 없다는 뜻입니다 (키가 없거나(코드 상수),
    Langfuse 조회가 실패해 fallback(코드 상수)으로 답한 경우). 호출부는 이 값이 있을
    때만 `ChatPromptTemplate` metadata에 실어 링크를 겁니다.
    """

    text: str
    langfuse_prompt: Any | None


FETCH_TIMEOUT_SECONDS = 2
"""Langfuse 조회 상한입니다. **SDK 기본(5s×3회 = 최대 15s+)을 그대로 쓰면 안 됩니다** —
냉시작·캐시 만료에 Langfuse가 죽어 있으면 그 시간만큼 요청 경로(챗봇 첫 토큰·분석 프롬프트
조회)가 막힙니다. fallback은 코드 상수라 곧바로 답할 수 있으니, 빠르게 포기하고 넘어갑니다.
자체 호스팅 Langfuse가 정상인데도 느리면 이 값을 올립니다."""

MAX_RETRIES = 1
"""일시적 blip 한 번만 감싸고 곧 fallback으로 갑니다. 장애가 지속되면 재시도는 지연만 늘립니다."""


def resolve_prompt(name: str, fallback: str, settings: Settings | None) -> ResolvedPrompt:
    """`name`의 production 프롬프트를 돌려줍니다. 키가 없으면 `fallback` 그대로.

    `label="production"`으로 고정합니다 — 배포에 쓰는 버전만 봅니다. `type="text"`는
    우리 지시문에 변수가 없어서입니다(변수가 있으면 `get_langchain_prompt()`가 필요합니다).

    `fetch_timeout_seconds`·`max_retries`로 상한을 겁니다 — Langfuse 장애가 요청 지연으로
    번지지 않게, 빠르게 fallback으로 degrade합니다.

    `.is_fallback`이면 링크를 만들지 않습니다. fallback은 코드 상수라 Langfuse에 대응하는
    버전이 없고, 공식 문서도 fallback이 쓰이면 링크하지 말라고 합니다.
    """
    if settings is None or not settings.langfuse_public_key.get_secret_value():
        return ResolvedPrompt(fallback, None)
    client = get_client().get_prompt(
        name,
        label="production",
        type="text",
        fallback=fallback,
        max_retries=MAX_RETRIES,
        fetch_timeout_seconds=FETCH_TIMEOUT_SECONDS,
    )
    return ResolvedPrompt(client.prompt, None if client.is_fallback else client)

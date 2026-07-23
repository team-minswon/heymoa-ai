"""프롬프트를 런타임에 정합니다.

**키가 곧 스위치입니다** (`tracing.py`와 같은 규칙). Langfuse 키가 없으면 코드 상수를
그대로 씁니다. 키가 있으면 Langfuse에서 당기되, **fallback으로 코드 상수를 함께 넘겨**
Langfuse가 죽어도 챗봇·분석이 살아 있게 합니다 — SDK가 fetch 실패 시 fallback을 돌려줍니다.
"""

from langfuse import get_client

from heymoa_ai.infrastructure.config import Settings

__all__ = ["resolve_prompt"]


def resolve_prompt(name: str, fallback: str, settings: Settings | None) -> str:
    """`name`의 production 프롬프트를 돌려줍니다. 키가 없으면 `fallback` 그대로.

    `label="production"`으로 고정합니다 — 배포에 쓰는 버전만 봅니다. `type="text"`는
    우리 지시문에 변수가 없어서입니다(변수가 있으면 `get_langchain_prompt()`가 필요합니다).
    """
    if settings is None or not settings.langfuse_public_key.get_secret_value():
        return fallback
    return get_client().get_prompt(name, label="production", type="text", fallback=fallback).prompt

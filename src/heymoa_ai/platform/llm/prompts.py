"""프롬프트를 런타임에 정합니다.

**키가 곧 스위치입니다** (`tracing.py`와 같은 규칙). 어느 구현을 쓸지는 조립 지점이 한 번
정하고, 부르는 쪽은 `PromptSource`만 압니다.
"""

from typing import Any, NamedTuple, Protocol

from langfuse import get_client

__all__ = ["LangfusePrompts", "PromptSource", "ResolvedPrompt", "StaticPrompts"]

FETCH_TIMEOUT_SECONDS = 2
MAX_RETRIES = 1


class ResolvedPrompt(NamedTuple):
    text: str
    langfuse_prompt: Any | None


class PromptSource(Protocol):
    """지시문 하나를 내놓습니다. 조회에 실패해도 `fallback`으로 답해야 합니다."""

    def resolve(self, name: str, fallback: str) -> ResolvedPrompt: ...


class StaticPrompts:
    """코드 상수를 그대로 씁니다. Langfuse 키가 없을 때의 구현입니다."""

    def resolve(self, name: str, fallback: str) -> ResolvedPrompt:
        return ResolvedPrompt(fallback, None)


class LangfusePrompts:
    """Langfuse의 production 프롬프트를 씁니다. 죽어 있으면 `fallback`으로 내려갑니다."""

    def resolve(self, name: str, fallback: str) -> ResolvedPrompt:
        """`name`의 production 프롬프트를 돌려줍니다.

        `label="production"`으로 고정합니다 — 배포에 쓰는 버전만 봅니다. `type="text"`는
        우리 지시문에 변수가 없어서입니다.

        상한을 짧게 겁니다. SDK 기본(5s×3회)을 그대로 쓰면 Langfuse가 죽어 있을 때 그 시간이
        곧 챗봇 첫 토큰 지연입니다. fallback은 코드 상수라 곧바로 답할 수 있습니다.

        `.is_fallback`이면 링크를 만들지 않습니다 — 대응하는 Langfuse 버전이 없습니다.
        """
        client = get_client().get_prompt(
            name,
            label="production",
            type="text",
            fallback=fallback,
            max_retries=MAX_RETRIES,
            fetch_timeout_seconds=FETCH_TIMEOUT_SECONDS,
        )
        return ResolvedPrompt(client.prompt, None if client.is_fallback else client)

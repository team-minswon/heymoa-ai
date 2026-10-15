import asyncio
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple, NewType

from langchain_core.messages import AnyMessage, BaseMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable, RunnableConfig
from langfuse import get_client

from heymoa.application.policies.runtime import PromptFetchPolicy
from heymoa.domain.value_objects.prompt_version import prompt_version

__all__ = [
    "LangfusePrompts",
    "PerRun",
    "ProductionPrompts",
    "PromptSource",
    "ResolvedPrompt",
    "Stable",
    "StaticPrompts",
    "call_linked",
    "with_prompt_metadata",
    "per_run",
    "stable",
]

HISTORY = "messages"

Stable = NewType("Stable", tuple[BaseMessage, ...])
"""배포 사이에만 바뀌는 자리입니다. 프롬프트 지시가 여기 옵니다."""

PerRun = NewType("PerRun", tuple[BaseMessage, ...])
"""실행 하나 동안 고정인 자리입니다. 분석의 전사와 원장이 여기 옵니다.

**같은 실행 안에서 갈리는 것을 여기 두면 안 됩니다.** 섹션 셋이 같은 전사를 쓰고도
캐시가 한 번도 안 걸립니다.
"""


def stable(*messages: BaseMessage) -> Stable:
    return Stable(messages)


def per_run(*messages: BaseMessage) -> PerRun:
    return PerRun(messages)


class ResolvedPrompt(NamedTuple):
    name: str
    """`prompts.yml` 의 이름입니다. 코드가 그 자리에서 만든 지시는 비어 있고 버전 라벨을 달지 않습니다."""
    text: str
    langfuse_prompt: Any | None = None

    @property
    def version(self) -> str:
        """원본 위치와 무관하게 실제 호출에 쓴 UTF-8 본문으로 식별합니다."""
        return prompt_version(self.text)


class PromptSource(ABC):
    """프롬프트 원본. `Protocol`이 아니라 `ABC`입니다 (`spec.md` B절)."""

    @abstractmethod
    async def resolve(self, name: str) -> ResolvedPrompt:
        """이름으로 찾습니다. 없으면 올립니다 — 조용히 빈 지시로 돌면 안 됩니다."""


class StaticPrompts(PromptSource):
    def __init__(self, prompts: Mapping[str, str]) -> None:
        self._prompts = prompts

    async def resolve(self, name: str) -> ResolvedPrompt:
        return ResolvedPrompt(name, self._prompts[name])


class LangfusePrompts(PromptSource):
    def __init__(self, fallbacks: Mapping[str, str], fetch: PromptFetchPolicy) -> None:
        self._fallbacks = fallbacks
        self._fetch = fetch

    async def resolve(self, name: str) -> ResolvedPrompt:
        return await asyncio.to_thread(self._resolve, name)

    def _resolve(self, name: str) -> ResolvedPrompt:
        prompt = get_client().get_prompt(
            name,
            label="production",
            type="text",
            fallback=self._fallbacks[name],
            max_retries=self._fetch.max_retries,
            fetch_timeout_seconds=self._fetch.timeout_seconds,
        )
        return ResolvedPrompt(name, prompt.prompt, None if prompt.is_fallback else prompt)


class ProductionPrompts(PromptSource):
    """대조 전용입니다. **캐시도 fallback도 안 씁니다.**

    요청 경로(`LangfusePrompts`)는 조회가 흔들려도 서비스를 살리려고 캐시된 옛 값이나
    코드 상수로 답합니다. 그 답으로 대조하면 Langfuse가 죽은 동안에도 계속 "같음"으로
    보입니다. 여기서는 조회가 실패하면 예외를 그대로 내고, 부르는 쪽(`drift.audit`)이
    그것을 "확인 못 함"으로 셉니다.

    `client`를 안 주면 전역 클라이언트를 씁니다. 스크립트는 자기가 만든 것을 넘깁니다.
    """

    def __init__(self, fetch: PromptFetchPolicy, *, client: Any | None = None) -> None:
        self._fetch = fetch
        self._client = client

    async def resolve(self, name: str) -> ResolvedPrompt:
        return await asyncio.to_thread(self._resolve, name)

    def _resolve(self, name: str) -> ResolvedPrompt:
        client = self._client if self._client is not None else get_client()
        prompt = client.get_prompt(
            name,
            label="production",
            type="text",
            cache_ttl_seconds=0,
            max_retries=self._fetch.max_retries,
            fetch_timeout_seconds=self._fetch.timeout_seconds,
        )
        return ResolvedPrompt(name, prompt.prompt, prompt)


async def call_linked(
    model: Runnable[Any, Any],
    resolved: ResolvedPrompt,
    fixed: Stable,
    shared: PerRun,
    history: Sequence[AnyMessage],
    config: RunnableConfig | None = None,
) -> Any:
    """이 호출을 Langfuse의 프롬프트 버전에 붙여서 부릅니다.

    **슬롯의 축은 무엇마다 바뀌느냐입니다.** 배포마다(`Stable`) → 실행마다(`PerRun`) →
    턴마다(이력) 순으로 붙습니다. 캐시가 앞에서부터 일치하는 구간만 먹어서 자주 바뀌는
    것이 앞에 서면 그 뒤가 전부 무효입니다. 뒤집혀도 오류가 안 나고 요금과 지연만
    오릅니다. 타입을 갈라 둔 것이 그래서입니다.

    `config`는 이 호출에만 붙는 것입니다. 섹션별 시도 횟수처럼 trace에서 갈라 봐야
    하는 값이 여기로 옵니다.

    링크는 template의 `on_chain_start`에서만 등록됩니다. 모델 config의 metadata로
    넣으면 벗겨집니다. `from_template`이 아니라 `from_messages` + 메시지 인스턴스를
    쓰는 이유는 둘입니다 — `from_template`이 과거 링크를 깨뜨린 이력이 있고
    (langfuse#5374), 메시지 인스턴스는 전사에 섞인 `{}`를 변수로 오해하지 않습니다.
    """
    prefix = (*fixed, *shared)
    config = with_prompt_metadata(config, resolved)
    if resolved.langfuse_prompt is None:
        return await model.ainvoke([*prefix, *history], config=config)
    template = ChatPromptTemplate.from_messages([*prefix, MessagesPlaceholder(HISTORY)])
    template.metadata = {"langfuse_prompt": resolved.langfuse_prompt}
    return await (template | model).ainvoke({HISTORY: list(history)}, config=config)


def with_prompt_metadata(config: RunnableConfig | None, resolved: ResolvedPrompt) -> RunnableConfig:
    """호출 기록기가 읽는 프롬프트 이름·버전을 이 호출의 metadata 에 답니다."""
    given: RunnableConfig = config or {}
    if not resolved.name:
        return given
    metadata = {
        **given.get("metadata", {}),
        "prompt": resolved.name,
        "prompt_version": resolved.version,
    }
    return {**given, "metadata": metadata}

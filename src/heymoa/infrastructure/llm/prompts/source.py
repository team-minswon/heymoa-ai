from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple, NewType

from langchain_core.messages import AnyMessage, BaseMessage
from langchain_core.runnables import Runnable, RunnableConfig

from heymoa.domain.value_objects.prompt_version import prompt_version

__all__ = [
    "PerRun",
    "PromptSource",
    "ResolvedPrompt",
    "Stable",
    "StaticPrompts",
    "call_linked",
    "with_prompt_metadata",
    "per_run",
    "stable",
]

Stable = NewType("Stable", tuple[BaseMessage, ...])
"""배포 사이에만 바뀌는 자리입니다. 프롬프트 지시가 여기 옵니다."""

PerRun = NewType("PerRun", tuple[BaseMessage, ...])
"""실행 하나 동안 고정인 자리입니다. 분석의 전사와 원장이 여기 옵니다."""


def stable(*messages: BaseMessage) -> Stable:
    return Stable(messages)


def per_run(*messages: BaseMessage) -> PerRun:
    return PerRun(messages)


class ResolvedPrompt(NamedTuple):
    name: str
    """지시문 묶음의 이름입니다. 코드가 그 자리에서 만든 지시면 비어 있습니다."""
    text: str

    @property
    def version(self) -> str:
        """실제 호출에 쓴 UTF-8 본문으로 버전을 식별합니다."""
        return prompt_version(self.text)


class PromptSource(ABC):
    """프롬프트 원본의 계약입니다."""

    @abstractmethod
    async def resolve(self, name: str) -> ResolvedPrompt:
        """이름으로 프롬프트를 찾습니다. 없으면 예외를 던집니다."""


class StaticPrompts(PromptSource):
    def __init__(self, prompts: Mapping[str, str]) -> None:
        self._prompts = prompts

    async def resolve(self, name: str) -> ResolvedPrompt:
        return ResolvedPrompt(name, self._prompts[name])


async def call_linked(
    model: Runnable[Any, Any],
    resolved: ResolvedPrompt,
    fixed: Stable,
    shared: PerRun,
    history: Sequence[AnyMessage],
    config: RunnableConfig | None = None,
) -> Any:
    """프롬프트 이름·버전을 달아 이 호출을 부릅니다.

    슬롯은 배포마다(`Stable`), 실행마다(`PerRun`), 턴마다(이력) 순으로 붙습니다.

    Args:
        config: 이 호출에만 붙는 실행 설정입니다.
    """
    prefix = (*fixed, *shared)
    return await model.ainvoke([*prefix, *history], config=with_prompt_metadata(config, resolved))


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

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


async def call_linked(
    model: Runnable[Any, Any],
    resolved: ResolvedPrompt,
    fixed: Stable,
    shared: PerRun,
    history: Sequence[AnyMessage],
    config: RunnableConfig | None = None,
) -> Any:
    """이 호출을 프롬프트 이름·버전과 함께 부릅니다. 호출 기록기가 그 라벨로 셉니다.

    **슬롯의 축은 무엇마다 바뀌느냐입니다.** 배포마다(`Stable`) → 실행마다(`PerRun`) →
    턴마다(이력) 순으로 붙습니다. 캐시가 앞에서부터 일치하는 구간만 먹어서 자주 바뀌는
    것이 앞에 서면 그 뒤가 전부 무효입니다. 뒤집혀도 오류가 안 나고 요금과 지연만
    오릅니다. 타입을 갈라 둔 것이 그래서입니다.

    `config`는 이 호출에만 붙는 것입니다. 메시지 인스턴스로 보내므로 전사에 섞인 `{}`를 변수로
    오해하지 않습니다.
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

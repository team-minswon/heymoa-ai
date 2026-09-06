"""하위 agent 하나 = 서브그래프 하나.

**자기를 자기가 조립합니다.** 부르는 쪽은 이름과 재료만 주고 안에 무슨 노드가
있는지 모릅니다. 이름별 규칙은 `registry.py`가 갖습니다.
"""

from collections.abc import Awaitable, Callable

from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.providers.loop import ProviderGraph, build_provider_loop
from heymoa.infrastructure.agent.chatbot.providers.nodes.routing import MODEL, TOOLS
from heymoa.infrastructure.agent.chatbot.providers.registry import guard_for
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

__all__ = ["MODEL", "TOOLS", "ProviderGraph", "build_provider_graph"]


def build_provider_graph(
    name: str,
    spec: ProviderSpec,
    model: BaseChatModel,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    rejection: Callable[[], Awaitable[str]],
) -> ProviderGraph:
    return build_provider_loop(spec, model, prompts, catalog, deps, rejection, guard_for(name))

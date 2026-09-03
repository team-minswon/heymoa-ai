"""모델에게 무엇을 보여주나.

**연동 안 된 provider의 핸드오프는 아예 안 보입니다.** 없는 것을 부르고 실패하는
것보다 낫고, 도구 스키마가 연동 상태로만 갈리므로 프롬프트 캐시는 대화 단위로
유지됩니다 — 연동은 대화 중에 안 바뀝니다.
"""

from collections.abc import Mapping, Sequence

from langchain_core.tools import BaseTool

from heymoa.application.policies.chat import ResolvedProfile
from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Binding"]


class Binding:
    """직결 도구와 핸드오프 선언을 한 번만 만들어 두고 턴마다 골라 냅니다."""

    def __init__(self, profile: ResolvedProfile, direct: Sequence[BaseTool]) -> None:
        self._profile = profile
        self._direct = list(direct)
        self._handoffs: Mapping[str, BaseTool] = {
            provider: tool.build_handoff_tool(provider, spec.intents)
            for provider, spec in profile.providers.items()
        }

    def visible(self, context: AgentContext) -> list[BaseTool]:
        connected = self._profile.connected_providers(context.credentials.values)
        return [*self._direct, *(self._handoffs[provider] for provider in connected)]

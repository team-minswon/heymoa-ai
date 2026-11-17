"""모델에게 무엇을 보여주나.

연동 안 된 provider의 핸드오프는 아예 안 보입니다. 없는 것을 부르고 실패하는
것보다 낫고, 도구 스키마가 연동 상태로만 갈리므로 프롬프트 캐시는 대화 단위로
유지됩니다 — 연동은 대화 중에 안 바뀝니다.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.tools import BaseTool

from heymoa.application.policies.chat import ExplorerSpec, ResolvedProfile
from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["INTEGRATIONS", "Binding"]

INTEGRATIONS = "integrations"
"""외부 도구 연결 상태 절입니다. 숨긴 핸드오프를 모델이 「없는 것」이 아니라 「연결 안 된 것」으로 압니다."""

_NAMES = {"github": "GitHub", "linear": "Linear", "heymoa": "heymoa"}


class Binding:
    """직결 도구·위임 선언·핸드오프 선언을 한 번만 만들어 두고 턴마다 골라 냅니다.

    선택 프로젝트가 있어야 하는 탐색 agent(승인 지식)는 프로젝트가 없는 턴에 안 보입니다. 맡겨도 찾을 곳이 없고,
    「선택 프로젝트: 없음」은 지도가 이미 말합니다.
    """

    def __init__(
        self,
        profile: ResolvedProfile,
        direct: Sequence[BaseTool],
        delegations: Sequence[tuple[ExplorerSpec, BaseTool]] = (),
        plan: dict[str, Any] | None = None,
        project_only: frozenset[str] = frozenset(),
        phrases: Mapping[str, str] | None = None,
    ) -> None:
        """`plan` 은 계획 도구입니다. 맡기는 구조일 때만 옵니다.

        `project_only` 는 맡기지 않는 구조에서 선택 프로젝트가 있어야 하는 직결 도구 이름입니다. 맡기는
        구조의 승인 지식 탐색처럼 프로젝트가 없는 턴에는 안 보입니다.

        `phrases` 는 도구 설명을 바꿔 끼울 그 언어의 문구입니다. 비면 한국어 본문 그대로입니다.
        """
        self._phrases = phrases or {}
        self._profile = profile
        self._direct = list(direct)
        self._project_only = project_only
        self._delegations = list(delegations)
        self._plan = [plan] if plan is not None else []
        self._handoffs: Mapping[str, BaseTool] = {
            provider: tool.build_handoff_tool(provider, spec.intents)
            for provider, spec in profile.providers.items()
        }

    @property
    def phrases(self) -> Mapping[str, str]:
        """오케스트레이터가 읽는 문구입니다. 도구 설명과 같은 언어입니다."""
        return self._phrases

    def visible(self, context: AgentContext) -> list[BaseTool | dict[str, Any]]:
        connected = self._profile.connected_providers(context.credentials.values)
        delegations = [
            tool
            for spec, tool in self._delegations
            if not spec.requires_projects or context.turn.project_ids
        ]
        direct = [
            tool
            for tool in self._direct
            if tool.name not in self._project_only or context.turn.project_ids
        ]
        tools: list[BaseTool | dict[str, Any]] = [
            *direct,
            *delegations,
            *self._plan,
            *(self._handoffs[provider] for provider in connected),
        ]
        return bindable(tools, self._phrases)

    def integrations(self, context: AgentContext) -> str:
        """provider 마다 연결 여부입니다. 연결된 것은 부를 핸드오프 이름을 같이 적습니다."""
        if not self._profile.providers:
            return ""
        connected = self._profile.connected_providers(context.credentials.values)
        phrases = self._phrases
        lines = [
            f"- {_NAMES.get(provider, provider)}: "
            + (
                phrases["chat/integrations/connected"].format(tool=tool.tool_name(provider))
                if provider in connected
                else phrases["chat/integrations/disconnected"]
            )
            for provider in self._profile.providers
        ]
        return fence(INTEGRATIONS, f"{phrases['chat/integrations/title']}\n" + "\n".join(lines))

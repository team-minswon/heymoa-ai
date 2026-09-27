"""조립 루트. **여기서만 계층을 엮습니다.**

갈래도 하위 agent도 스스로 조립합니다. 이 파일이 하는 일은 재료를 나눠 주고,
갈래 목록을 만들고, 기동 검증을 하는 것입니다.

새 갈래를 더할 때 고치는 곳은 `_build_branches`의 한 줄입니다. 하위 agent를 더할 때는
`profiles.yml` 블록 하나이고, 그 provider만의 규칙이 있으면
`providers/registry.py`에 한 줄입니다.
"""

from collections.abc import Awaitable, Callable

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.policies.chat import ResolvedProfile
from heymoa.infrastructure.agent.chatbot import orchestrator, providers
from heymoa.infrastructure.agent.chatbot.branches import direct_tools, handoff, refusal
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.agent.chatbot.orchestrator import AgentGraph
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch
from heymoa.infrastructure.agent.chatbot.stream.roles import NodeRoles
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

__all__ = ["DUPLICATE_PROMPT", "REJECTION_PROMPT", "ROLES", "build_agent_graph"]

REJECTION_PROMPT = "chat/rejection"
"""거절 `ToolMessage`의 본문입니다. 빈 문자열이면 모델이 거절을 무시하고 같은 호출을
다시 시도합니다. 그래서 코드에 박지 않고 프롬프트로 둡니다."""

DUPLICATE_PROMPT = "chat/duplicate"
"""같은 조회를 다시 부른 직결 도구에 돌려주는 본문입니다. 거절과 같은 이유로 프롬프트입니다."""

ROLES = NodeRoles(
    answers=frozenset({orchestrator.MODEL}),
    narrates=frozenset({providers.MODEL}),
)
"""어느 노드의 출력이 사용자에게 무엇으로 보이나. `events`가 이름을 모르게 하려고
여기서 채웁니다."""


def build_agent_graph(
    profile: ResolvedProfile,
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    checkpointer: BaseCheckpointSaver[str] | None,
) -> AgentGraph:
    _validate_profile(profile, catalog)
    direct = catalog.build_all_tools(profile.spec.tools, deps)
    branches = _build_branches(profile, models, prompts, catalog, deps, direct)
    graph = orchestrator.build_orchestrator_graph(
        profile,
        models.chat_model(profile.spec.orchestrator, watch_progress=True),
        prompts,
        Binding(profile, direct),
        build_retriever(profile.spec.context, profile.limits, deps),
        profile.limits.history,
        branches,
        refusal.build_branch(_known_tool_names(direct, profile)),
    )
    return graph.compile(checkpointer=checkpointer)


def _build_branches(
    profile: ResolvedProfile,
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    direct: list[BaseTool],
) -> list[Branch]:
    """순서가 판정 순서입니다. 이름으로 정확히 맡는 것이 먼저 옵니다."""
    rejection = _prompt_text(prompts, REJECTION_PROMPT)
    handoffs = [
        handoff.build_branch(
            name,
            spec,
            providers.build_provider_graph(
                name,
                spec,
                models.chat_model(spec, watch_progress=True),
                prompts,
                catalog,
                deps,
                rejection,
            ),
        )
        for name, spec in profile.providers.items()
    ]
    return [
        *handoffs,
        direct_tools.build_branch(direct, catalog, _prompt_text(prompts, DUPLICATE_PROMPT)),
    ]


def _known_tool_names(direct: list[BaseTool], profile: ResolvedProfile) -> tuple[str, ...]:
    """모델이 부를 수 있는 이름 전부입니다. 거절할 때 목록을 같이 알려줍니다.

    이름이 틀렸을 때 목록을 안 주면 모델이 다음 턴에 또 지어냅니다. 레거시
    `ToolNode`가 하던 일이라 갈래로 옮기면서 같이 옮겼습니다.
    """
    return (
        *(each.name for each in direct),
        *(handoff.tool.tool_name(name) for name in profile.providers),
    )


def _prompt_text(prompts: PromptSource, name: str) -> Callable[[], Awaitable[str]]:
    """그 프롬프트의 본문을 부를 때 받아 옵니다. 기동 때 받으면 Langfuse 갱신을 못 봅니다."""

    async def resolve() -> str:
        return (await prompts.resolve(name)).text

    return resolve


def _validate_profile(profile: ResolvedProfile, catalog: ToolCatalog) -> None:
    """기동 때 한 번 봅니다. 여기서 막지 않으면 런타임에 승인 없는 쓰기가 나갑니다."""
    bundles = [
        *profile.spec.tools,
        *(
            bundle
            for spec in profile.providers.values()
            for intent in spec.intents.values()
            for bundle in intent.tools
        ),
    ]
    if unknown := catalog.unknown_bundles(bundles):
        raise ValueError(f"도구 카탈로그에 없는 묶음입니다: {sorted(unknown)}")
    if catalog.has_write(profile.spec.tools):
        raise ValueError("오케스트레이터 직결 도구에는 쓰기 도구를 둘 수 없습니다")
    # 직결은 연동 필터 없이 통째로 바인딩됩니다. 연동이 필요한 도구가 섞이면 안
    # 연결한 사용자에게도 보이고, 부르면 401로 끝납니다.
    if needed := catalog.needs_credentials(profile.spec.tools):
        raise ValueError(f"직결 도구에는 연동이 필요한 것을 둘 수 없습니다: {sorted(needed)}")

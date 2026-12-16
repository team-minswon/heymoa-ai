"""채팅 그래프의 조립 루트입니다. 재료를 나눠 주고 갈래 목록을 만들고 기동 검증을 합니다."""

from collections.abc import Awaitable, Callable, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.policies.chat import ResolvedProfile
from heymoa.application.services.chat.plan import UNAVAILABLE
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot import explorers, orchestrator, providers
from heymoa.infrastructure.agent.chatbot.branches import (
    direct_tools,
    explore,
    handoff,
    plan,
    refusal,
)
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.agent.chatbot.orchestrator import AgentGraph
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch
from heymoa.infrastructure.agent.chatbot.providers.guards import guard_for
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.tools.explorers import SUFFIX, contract_name, label_of
from heymoa.infrastructure.tools.plan import WRITE_PLAN, plan_tool

__all__ = [
    "ANSWER_NODES",
    "DUPLICATE_PROMPT",
    "NARRATION_NODES",
    "REFUSAL_PROMPT",
    "REJECTION_PROMPT",
    "RETRY_PROMPT",
    "build_agent_graph",
]

REJECTION_PROMPT = "providers/rejection"
"""사용자가 승인하지 않은 쓰기에 provider 루프가 답하는 본문의 프롬프트 이름입니다."""

REFUSAL_PROMPT = "chat/refusal"
"""아무 갈래도 맡지 않았거나 섞여 들어와 실행하지 않은 호출에 답하는 본문의 프롬프트 이름입니다."""

DUPLICATE_PROMPT = "chat/duplicate"
"""같은 조회를 다시 부른 직결 도구·탐색 도구에 돌려주는 본문의 프롬프트 이름입니다."""

RETRY_PROMPT = "explorers/retry"
"""못 찾은 하위 질문이 남은 보고에 답하는 본문의 프롬프트 이름입니다."""

ANSWER_NODES = frozenset({orchestrator.MODEL})
"""도구를 부르지 않은 출력이 곧 사용자에게 가는 답인 노드입니다."""

NARRATION_NODES = frozenset({providers.MODEL, explorers.MODEL})
"""도구를 부르기 전 계획을 쓰는 노드입니다. 그 문장은 진행 줄로 흘립니다."""


def build_agent_graph(
    profile: ResolvedProfile,
    select: Callable[[ChatTurn], ResolvedProfile],
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    checkpointer: BaseCheckpointSaver[str] | None,
) -> AgentGraph:
    """채팅 그래프 하나를 조립합니다. 오케스트레이터의 지시문과 모델은 턴마다 `select` 로 고릅니다."""
    _validate_profile(profile, catalog)
    direct = catalog.build_all_tools(profile.direct_tools(), deps)
    delegations = [
        (spec, catalog.build_all_tools([contract_name(name)], deps)[0])
        for name, spec in profile.delegated().items()
    ]
    loops = _build_explorer_loops(profile, models, prompts, deps)
    planned = (WRITE_PLAN,) if loops else ()
    refused = refusal.refusal_body(
        _prompt_text(prompts, REFUSAL_PROMPT),
        (*_known_tool_names([*direct, *(tool for _, tool in delegations)], profile), *planned),
    )
    branches = [
        *_build_handoffs(profile, models, prompts, catalog, deps),
        *_build_explorers(loops),
    ]
    if loops:
        workers = {
            name: explore.build_todo_graph(label_of(name), loop) for name, loop in loops.items()
        }
        branches.append(
            plan.build_branch(
                workers,
                profile.plan,
                unavailable=deps.phrases.get("code/chat/plan/unavailable", UNAVAILABLE),
            )
        )
    if direct:
        duplicate = _prompt_text(prompts, DUPLICATE_PROMPT)
        branches.append(direct_tools.build_branch(direct, catalog, duplicate, refused))
    graph = orchestrator.build_orchestrator_graph(
        lambda turn: _orchestrator(select(turn), models),
        prompts,
        Binding(
            profile,
            direct,
            delegations,
            plan_tool() if loops else None,
            _project_only(profile, catalog, deps),
            deps.phrases,
        ),
        build_retriever(profile.limits, deps),
        profile.limits.history,
        branches,
        refusal.build_branch(refused),
    )
    return graph.compile(checkpointer=checkpointer)


def _project_only(profile: ResolvedProfile, catalog: ToolCatalog, deps: ToolDeps) -> frozenset[str]:
    """선택 프로젝트가 있어야 하는 탐색 agent 에만 있는 직결 도구 이름을 돌려줍니다."""
    if profile.delegates():
        return frozenset()
    shared = {
        tool
        for spec in profile.explorers.values()
        if not spec.requires_projects
        for tool in spec.tools
    }
    only = [
        tool
        for spec in profile.explorers.values()
        if spec.requires_projects
        for tool in spec.tools
        if tool not in shared
    ]
    return frozenset(each.name for each in catalog.build_all_tools(only, deps))


def _orchestrator(
    profile: ResolvedProfile, models: ModelRegistry
) -> tuple[ResolvedProfile, BaseChatModel]:
    """턴마다 오케스트레이터의 지시문과 모델을 고릅니다."""
    return profile, models.chat_model(profile.orchestrator(), watch_progress=True)


def _build_handoffs(
    profile: ResolvedProfile,
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
) -> list[Branch]:
    """이름으로 맡는 핸드오프 갈래를 만듭니다."""
    rejection = _prompt_text(prompts, REJECTION_PROMPT)
    return [
        handoff.build_branch(
            name,
            spec,
            providers.build_provider_loop(
                spec,
                models.chat_model(spec, watch_progress=True),
                prompts,
                catalog,
                deps,
                rejection,
                guard_for(name),
            ),
            deps.phrases,
        )
        for name, spec in profile.providers.items()
    ]


def _build_explorer_loops(
    profile: ResolvedProfile,
    models: ModelRegistry,
    prompts: PromptSource,
    deps: ToolDeps,
) -> dict[str, explorers.ExplorerLoop]:
    """맡길 탐색 agent 마다 루프 하나를 만듭니다. 위임과 계획의 할 일이 같은 루프를 씁니다."""
    catalog = default_catalog(profile.limits.rendering.as_explorer())
    replies = (_prompt_text(prompts, DUPLICATE_PROMPT), _prompt_text(prompts, RETRY_PROMPT))
    return {
        name: explorers.build_explorer_loop(
            spec,
            models.chat_model(spec, watch_progress=True),
            prompts,
            catalog.build_all_tools(spec.tools, deps),
            catalog,
            replies,
            deps.phrases,
        )
        for name, spec in profile.delegated().items()
    }


def _build_explorers(loops: dict[str, explorers.ExplorerLoop]) -> list[Branch]:
    """맡길 탐색 agent 마다 위임 갈래 하나를 만듭니다."""
    return [
        explore.build_branch(name, contract_name(name).replace(".", "_"), label_of(name), loop)
        for name, loop in loops.items()
    ]


def _known_tool_names(direct: Sequence[BaseTool], profile: ResolvedProfile) -> tuple[str, ...]:
    """모델이 부를 수 있는 이름을 모두 돌려줍니다."""
    return (
        *(each.name for each in direct),
        *(handoff.tool.tool_name(name) for name in profile.providers),
    )


def _prompt_text(prompts: PromptSource, name: str) -> Callable[[], Awaitable[str]]:
    """그 프롬프트의 본문을 부를 때 받아 옵니다."""

    async def resolve() -> str:
        return (await prompts.resolve(name)).text

    return resolve


def _validate_profile(profile: ResolvedProfile, catalog: ToolCatalog) -> None:
    """기동 때 profile 을 검증합니다."""
    reads = [
        *profile.direct_tools(),
        *(tool for spec in profile.explorers.values() for tool in spec.tools),
    ]
    bundles = [
        *reads,
        *(contract_name(name) for name in profile.delegated()),
        *(
            bundle
            for spec in profile.providers.values()
            for intent in spec.intents.values()
            for bundle in intent.tools
        ),
    ]
    if unknown := catalog.unknown_bundles(bundles):
        raise ValueError(f"도구 카탈로그에 없는 묶음입니다: {sorted(unknown)}")
    if catalog.has_write(reads):
        raise ValueError("직결 도구와 탐색 도구에는 쓰기 도구를 둘 수 없습니다")
    if needed := catalog.needs_credentials(reads):
        raise ValueError(f"직결·탐색 도구에는 연동이 필요한 것을 둘 수 없습니다: {sorted(needed)}")
    if nested := sorted(tool for tool in reads if tool.endswith(SUFFIX)):
        raise ValueError(f"탐색 agent 는 다른 탐색 agent 에 맡기지 않습니다: {nested}")

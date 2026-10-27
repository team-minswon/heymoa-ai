"""조립 루트입니다. 재료를 나눠 주고, 갈래 목록을 만들고, 기동 검증을 합니다.

하위 agent 는 `profiles.yml` 블록 하나로 더하고, 그 provider 만의 규칙이 있으면
`providers/guards.py` 에 더합니다. 탐색 agent 도 `explorers:` 블록 하나이고, 위임 선언은
`tools/explorers.py` 에 이름과 설명 한 줄입니다.
"""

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
from heymoa.infrastructure.llm.prompts import PromptSource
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
"""사용자가 승인하지 않은 쓰기에 provider 루프가 답하는 본문입니다. 빈 문자열이면 모델이 거절을
무시하고 같은 호출을 다시 시도합니다. 그래서 코드에 박지 않고 프롬프트로 둡니다. 읽는 쪽이 provider
모델이라 `providers/` 아래 있습니다."""

REFUSAL_PROMPT = "chat/refusal"
"""아무 갈래도 맡지 않았거나 섞여 들어와 실행하지 않은 호출에 답하는 본문입니다. 다시 부르는 법을
가르치는 지시라 프롬프트이고, 부를 수 있는 도구 목록은 코드가 뒤에 붙입니다."""

DUPLICATE_PROMPT = "chat/duplicate"
"""같은 조회를 다시 부른 직결 도구·탐색 도구에 돌려주는 본문입니다. 거절과 같은 이유로 프롬프트입니다."""

RETRY_PROMPT = "explorers/retry"
"""못 찾은 하위 질문이 남은 보고에 답하는 본문입니다. 다시 찾게 하는 지시라 프롬프트입니다."""

ANSWER_NODES = frozenset({orchestrator.MODEL})
"""도구를 안 부른 출력이 곧 사용자에게 가는 답인 노드입니다. 도구를 같이 부른 출력의 글은 단계 줄로 섭니다."""

NARRATION_NODES = frozenset({providers.MODEL, explorers.MODEL})
"""도구를 부르기 전 계획을 쓰는 노드입니다. 그 문장은 답이 아니라 진행 줄로 섭니다."""


def build_agent_graph(
    profile: ResolvedProfile,
    select: Callable[[ChatTurn], ResolvedProfile],
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    checkpointer: BaseCheckpointSaver[str] | None,
) -> AgentGraph:
    """채팅 그래프 하나를 조립합니다. 도구와 갈래는 profile 과 상관없이 같아 `profile` 아무것으로나
    한 번 조립하고, 오케스트레이터의 지시문과 모델은 턴마다 `select` 로 고릅니다."""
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
    """맡기지 않는 구조에서 선택 프로젝트가 있어야 하는 탐색 agent 에만 있는 직결 도구 이름입니다."""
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
    """같은 옵션의 클라이언트는 registry 가 하나만 만들어 두므로 턴마다 불러도 새로 만들지 않습니다."""
    return profile, models.chat_model(profile.orchestrator(), watch_progress=True)


def _build_handoffs(
    profile: ResolvedProfile,
    models: ModelRegistry,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
) -> list[Branch]:
    """이름으로 정확히 맡는 핸드오프 갈래입니다. 순서가 판정 순서라 직결 갈래보다 앞에 섭니다."""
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
    """맡길 탐색 agent 마다 루프 하나입니다. 끈 구조면 비어 있습니다. 위임과 계획의 할 일이 같은 루프를 씁니다.

    탐색 agent 의 도구는 탐색 쪽 결과 예산으로 만듭니다. 그 결과는 checkpoint 에 남지 않습니다.
    """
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
    """맡길 탐색 agent 마다 위임 갈래 하나입니다."""
    return [
        explore.build_branch(name, contract_name(name).replace(".", "_"), label_of(name), loop)
        for name, loop in loops.items()
    ]


def _known_tool_names(direct: Sequence[BaseTool], profile: ResolvedProfile) -> tuple[str, ...]:
    """모델이 부를 수 있는 이름 전부입니다. 거절할 때 목록을 같이 알려줍니다.

    이름이 틀렸을 때 목록을 안 주면 모델이 다음 턴에 또 지어냅니다. 레거시
    `ToolNode`가 하던 일이라 갈래로 옮기면서 같이 옮겼습니다.
    """
    return (
        *(each.name for each in direct),
        *(handoff.tool.tool_name(name) for name in profile.providers),
    )


def _prompt_text(prompts: PromptSource, name: str) -> Callable[[], Awaitable[str]]:
    """그 프롬프트의 본문을 부를 때 받아 옵니다. 기동 때 받으면 실행마다 지정한 버전을 못 따릅니다."""

    async def resolve() -> str:
        return (await prompts.resolve(name)).text

    return resolve


def _validate_profile(profile: ResolvedProfile, catalog: ToolCatalog) -> None:
    """기동 때 한 번 봅니다. 여기서 막지 않으면 런타임에 승인 없는 쓰기가 나갑니다."""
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
    # 직결·탐색 도구는 연동 필터 없이 통째로 바인딩됩니다. 연동이 필요한 도구가 섞이면 안
    # 연결한 사용자에게도 보이고, 부르면 401로 끝납니다.
    if needed := catalog.needs_credentials(reads):
        raise ValueError(f"직결·탐색 도구에는 연동이 필요한 것을 둘 수 없습니다: {sorted(needed)}")
    if nested := sorted(tool for tool in reads if tool.endswith(SUFFIX)):
        raise ValueError(f"탐색 agent 는 다른 탐색 agent 에 맡기지 않습니다: {nested}")

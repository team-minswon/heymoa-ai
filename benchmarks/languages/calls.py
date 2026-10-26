from collections.abc import Callable
from functools import cache
from typing import Any

from benchmarks.experiment.definition import Workflow
from heymoa.application.policies.chat import ChatPolicy
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.agent.chatbot.branches.handoff.tool import build_handoff_tool
from heymoa.infrastructure.agent.chatbot.explorers.report import report_tool
from heymoa.infrastructure.agent.chatbot.tool_texts import Bindable, tool_texts
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.plan import plan_tool

__all__ = ["called_phrases", "called_prompts", "chat_tool_texts"]

_CHAT_PHRASES = "chat/"

_CHAT_FAMILIES = frozenset({"chat", "explorers", "providers", "web"})
"""채팅은 질문에 따라 안내·탐색·공급자 지시문을 골라 불러서, 이 머리의 지시문을 모두 부를 수 있다고 봅니다."""


def _live(policies: Policies) -> frozenset[str]:
    return frozenset({policies.live.context.prompt, policies.live.precision_judge.prompt})


def _meeting_summary(policies: Policies) -> frozenset[str]:
    analysis = policies.meeting_analysis
    return frozenset(
        {
            policies.agendas.final.prompt,
            analysis.meeting_links.agenda.prompt,
            analysis.agenda_prose.prompt,
            analysis.meeting_overview.prompt,
        }
    )


def _chat(_applied: Policies) -> frozenset[str]:
    """채팅은 이름을 자리에서 고르지 않고 한국어 묶음에 있는 채팅 지시문 전부를 부를 수 있다고 봅니다."""
    korean = load_policies().prompt_fallbacks
    return frozenset(name for name in korean if name.split("/")[0] in _CHAT_FAMILIES)


_CALLED: dict[Workflow, Callable[[Policies], frozenset[str]]] = {
    Workflow.LIVE: _live,
    Workflow.MEETING_SUMMARY: _meeting_summary,
    Workflow.CHAT: _chat,
}


def called_prompts(workflow: Workflow, applied: Policies) -> frozenset[str] | None:
    """실행기가 부르는 지시문 이름입니다. 한국어 밖에서 돌 수 없는 실행기는 None 입니다.

    Args:
        applied: 조건의 덮어쓰기까지 적용한 정책입니다. 조건이 자리의 지시문 이름을 바꿀 수 있습니다.
    """
    called = _CALLED.get(workflow)
    return None if called is None else called(applied)


def chat_tool_texts(chat: ChatPolicy) -> dict[str, str]:
    """채팅이 모델에 묶을 수 있는 도구 전부의 문구 키와 한국어 본문입니다. 번역 대상 목록입니다.

    카탈로그 도구·보고·계획·핸드오프입니다. 도구를 세우기만 하고 부르지 않아 의존은 비워 둡니다.
    """
    catalog = default_catalog(chat.limits.rendering)
    unused: dict[str, Any] = dict.fromkeys(("search", "knowledge", "graph", "proposals"))
    deps = ToolDeps(**unused, external=None, external_writes=False)  # type: ignore[arg-type]
    tools: list[Bindable] = [
        *catalog.build_all_tools(catalog.bundle_names, deps),
        report_tool(),
        plan_tool(),
        *(build_handoff_tool(name, spec.intents) for name, spec in chat.providers.items()),
    ]
    return tool_texts(tools)


@cache
def _chat_phrases() -> tuple[str, ...]:
    """도구 문구와, 한국어 문구 파일의 `chat/` 키(근거 렌더·맥락 문구)입니다."""
    korean = load_policies()
    rendered = (name for name in korean.phrases if name.startswith(_CHAT_PHRASES))
    return (*chat_tool_texts(korean.chat), *rendered)


def _summary_phrases() -> tuple[str, ...]:
    return (*SettlePhrases.names(), *SummaryPhrases.names())


_PHRASES: dict[Workflow, Callable[[], tuple[str, ...]]] = {
    Workflow.LIVE: LivePhrases.names,
    Workflow.MEETING_SUMMARY: _summary_phrases,
    Workflow.CHAT: _chat_phrases,
}


def called_phrases(workflow: Workflow) -> frozenset[str]:
    """실행기가 모델 입력에 끼우는 문구 이름입니다."""
    names = _PHRASES.get(workflow)
    return frozenset(names() if names else ())

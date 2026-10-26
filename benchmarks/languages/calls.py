from collections.abc import Callable

from benchmarks.experiment.definition import Workflow
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

__all__ = ["called_phrases", "called_prompts"]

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


_PHRASES: dict[Workflow, tuple[str, ...]] = {
    Workflow.LIVE: LivePhrases.names(),
    Workflow.MEETING_SUMMARY: (*SettlePhrases.names(), *SummaryPhrases.names()),
}


def called_phrases(workflow: Workflow) -> frozenset[str]:
    """실행기가 모델 입력에 끼우는 문구 이름입니다."""
    return frozenset(_PHRASES.get(workflow, ()))

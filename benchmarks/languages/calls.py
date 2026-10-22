from collections.abc import Callable

from benchmarks.experiment.definition import Workflow
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.policies.loading import Policies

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


def _chat(policies: Policies) -> frozenset[str]:
    return frozenset(
        name for name in policies.prompt_fallbacks if name.split("/")[0] in _CHAT_FAMILIES
    )


_CALLED: dict[Workflow, Callable[[Policies], frozenset[str]]] = {
    Workflow.LIVE: _live,
    Workflow.MEETING_SUMMARY: _meeting_summary,
    Workflow.CHAT: _chat,
}


def called_prompts(workflow: Workflow, reference: Policies) -> frozenset[str] | None:
    """실행기가 부르는 지시문 이름입니다. 한국어 밖에서 돌 수 없는 실행기는 None 입니다.

    Args:
        reference: 이름을 읽을 정책입니다. 채팅은 묶음의 이름을 세므로 한국어 묶음을 줍니다.
    """
    called = _CALLED.get(workflow)
    return None if called is None else called(reference)


def called_phrases(workflow: Workflow) -> frozenset[str]:
    """실행기가 모델 입력에 끼우는 문구 이름입니다."""
    return frozenset(SettlePhrases.names()) if workflow is Workflow.MEETING_SUMMARY else frozenset()

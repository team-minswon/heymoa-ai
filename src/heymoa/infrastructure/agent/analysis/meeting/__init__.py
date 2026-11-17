"""회의 분석의 모델 호출. 엔진(`call`) 하나를 포트별 어댑터 셋(연결 판정 · 배정 · 안건 글)이 나눠 씁니다."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.analysis.meeting.assignments import LangChainAssignments
from heymoa.infrastructure.agent.analysis.meeting.call import MeetingModelCall
from heymoa.infrastructure.agent.analysis.meeting.links import LangChainLinkJudge
from heymoa.infrastructure.agent.analysis.meeting.prose import LangChainAgendaProse
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

__all__ = ["MeetingModels", "build_meeting_models"]


@dataclass(frozen=True, slots=True)
class MeetingModels:
    links: LangChainLinkJudge
    assignments: LangChainAssignments
    prose: LangChainAgendaProse


def build_meeting_models(
    policy: MeetingAnalysisPolicy,
    models: ModelRegistry,
    prompts: PromptSource,
    *,
    summary: SummaryPhrases,
    call_limit: AbstractAsyncContextManager[object] | None = None,
    phrases: Mapping[str, str] | None = None,
) -> MeetingModels:
    """엔진 하나를 셋이 나눠 씁니다. 그래서 `call_limit` 도 셋이 같이 겁니다."""
    labels = (phrases or {}) if summary.language is Language.EN else None
    call = MeetingModelCall(policy, models, prompts, call_limit=call_limit, labels=labels)
    return MeetingModels(
        links=LangChainLinkJudge(call, policy.meeting_links, labels),
        assignments=LangChainAssignments(call, policy.assignments),
        prose=LangChainAgendaProse(
            call, prose=policy.agenda_prose, overview=policy.meeting_overview, summary=summary
        ),
    )

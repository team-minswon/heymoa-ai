"""정책. 그래프를 세우는 테스트가 전부 이것을 씁니다.

**정책 자체의 검증 규칙은 여기서 안 봅니다.** 그건 `application/policies` 테스트의 몫이고,
여기 있는 것은 "정상적인 정책"입니다.
"""

from typing import Any

from heymoa.application.policies.chat import ChatPolicy
from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy, SectionPolicy
from heymoa.domain.entities.analysis import MAX_EVIDENCE
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.policies.loading import load_policies

__all__ = [
    "MAX_CONTEXT_SEGMENTS",
    "POOL",
    "SECTION_KEYS",
    "analysis_policy",
    "chat_policy",
    "limits",
    "profile",
]

SECTION_KEYS = ("overview", "action_items", "decisions")


def limits(
    retry: int = 1,
    timeout_seconds: float = 25,
    max_items: int = 5,
    max_evidence: int = MAX_EVIDENCE,
) -> AnalysisLimits:
    """정상적인 예산입니다. 개수 상한은 대부분의 테스트가 신경 쓰지 않습니다."""
    return AnalysisLimits(
        retry=retry,
        timeout_seconds=timeout_seconds,
        max_items=max_items,
        max_evidence=max_evidence,
    )


def analysis_policy(
    retry: int = 1, timeout_seconds: float = 25, **per_section: int
) -> AnalysisPolicy:
    """섹션 셋짜리입니다. `per_section`으로 그 섹션만 재시도를 다르게 줍니다."""
    return AnalysisPolicy(
        limits=limits(retry=retry, timeout_seconds=timeout_seconds),
        sections=tuple(
            SectionPolicy(
                key=key,
                prompt=f"analysis/{key}",
                model="openai/gpt-5-mini",
                instruction="무언가를 뽑아라",
                retry=per_section.get(key),
            )
            for key in SECTION_KEYS
        ),
    )


LIMITS = {
    "history": {"intact_turns": 1, "max_chars": 8000},
    "orchestrator_steps": 6,
    "correction": {"min_overlap": 0.5, "search_hits": 5},
    "rendering": {
        "note_chars": 8000,
        "summary_chars": 4000,
        "tool_result_chars": 4000,
        "search_hits": 10,
        "knowledge_page_items": 50,
        "knowledge_index_items": 30,
        "narration_chars": 40,
        "scoped_transcript_chars": 6000,
    },
}

PROVIDERS = {
    "linear": {
        "model": "openai/gpt-5",
        "prompt": "providers/linear",
        "max_steps": 8,
        "intents": {"create": {"tools": ["linear.issues"]}},
    }
}


def chat_policy(**profiles: dict[str, object]) -> ChatPolicy:
    """역할을 안 주면 지금 `profiles.yml`과 같습니다 — **하나뿐입니다.**"""
    return ChatPolicy.model_validate(
        {"limits": LIMITS, "providers": PROVIDERS, "profiles": profiles or {"chat": profile()}}
    )


def profile(**overrides: object) -> dict[str, object]:
    return {
        "context": "scoped",
        "orchestrator": {"model": "openai/gpt-5", "prompt": "chat/scoped"},
        **overrides,
    }


POOL = DatabaseSettings(_env_file=None)
"""제품 기본값과 명시적인 환경변수를 쓰며 개발자 .env는 읽지 않습니다."""

MAX_CONTEXT_SEGMENTS = load_policies().live.max_context_segments
"""배포와 같은 폭입니다. 넓게 주면 shortlist 와 렌더 입력이 실제보다 넓어집니다."""

LANE = load_policies().lane
"""배포와 같은 실시간 lane 예산입니다. 테스트가 따로 정하면 실제와 다른 조건이 됩니다."""

TOOLS = load_policies().tools
"""배포와 같은 외부 도구 상한입니다."""


def transport(handler: Any = None) -> Transport:
    """배포와 같은 상한을 쥔 외부 호출 자리입니다. `handler` 로 응답을 갈아끼웁니다."""
    return Transport(TOOLS.http_timeout_seconds, handler)


RENDERING = load_policies().chat.limits.rendering
TURN = load_policies().chat.limits
CORRECTION = TURN.correction
"""배포와 같은 렌더링 예산입니다."""

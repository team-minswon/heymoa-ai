"""정책. 그래프를 세우는 테스트가 전부 이것을 씁니다.

**정책 자체의 검증 규칙은 여기서 안 봅니다.** 그건 `application/policies` 테스트의 몫이고,
여기 있는 것은 "정상적인 정책"입니다.
"""

from heymoa.application.policies.chat import ChatPolicy
from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy, SectionPolicy

__all__ = ["SECTION_KEYS", "analysis_policy", "chat_policy", "profile"]

SECTION_KEYS = ("overview", "action_items", "decisions")


def analysis_policy(
    retry: int = 1, timeout_seconds: float = 25, **per_section: int
) -> AnalysisPolicy:
    """섹션 셋짜리입니다. `per_section`으로 그 섹션만 재시도를 다르게 줍니다."""
    return AnalysisPolicy(
        limits=AnalysisLimits(retry=retry, timeout_seconds=timeout_seconds),
        sections=tuple(
            SectionPolicy(
                key=key,
                prompt=f"analysis/{key}",
                model="gpt-5-mini",
                instruction="무언가를 뽑아라",
                retry=per_section.get(key),
            )
            for key in SECTION_KEYS
        ),
    )


LIMITS = {"history": {"demote_after": 4, "max_chars": 8000}, "orchestrator_steps": 6}

PROVIDERS = {
    "linear": {
        "model": "gpt-5",
        "prompt": "providers/linear",
        "max_steps": 8,
        "intents": {"create": {"tools": ["linear.issues"]}},
    }
}


def chat_policy(**profiles: dict[str, object]) -> ChatPolicy:
    """역할을 안 주면 지금 `profiles.yml`과 같은 셋입니다."""
    return ChatPolicy.model_validate(
        {"limits": LIMITS, "providers": PROVIDERS, "profiles": profiles or _default_profiles()}
    )


def _default_profiles() -> dict[str, dict[str, object]]:
    return {
        "meeting": profile(when={"scope": "note", "kind": "shared"}, context="whole_note"),
        "note": profile(when={"scope": "note"}, context="whole_note"),
        "workspace": profile(when={}),
    }


def profile(**overrides: object) -> dict[str, object]:
    return {
        "context": "note_index",
        "orchestrator": {"model": "gpt-5", "prompt": "chat/workspace"},
        **overrides,
    }

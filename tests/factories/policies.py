"""정책. 그래프를 세우는 테스트가 전부 이것을 씁니다.

**정책 자체의 검증 규칙은 여기서 안 봅니다.** 그건 `application/policies` 테스트의 몫이고,
여기 있는 것은 "정상적인 정책"입니다.
"""

from typing import Any

from heymoa.application.policies.chat import ChatPolicy
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = [
    "MAX_CONTEXT_SEGMENTS",
    "RUN_LEASE",
    "chat_policy",
    "profile",
]

LIMITS = {
    "history": {"intact_turns": 1, "max_chars": 8000},
    "orchestrator_steps": 6,
    "max_concurrent_reads": 6,
    "rendering": {
        "found_line_chars": 120,
        "hop_window_lines": 6,
        "summary_chars": 4000,
        "tool_result_chars": 4000,
        "explorer_result_chars": 12000,
        "search_hits": 10,
        "proposal_candidate_pool": 50,
        "knowledge_page_items": 50,
        "knowledge_index_items": 30,
        "knowledge_index_tasks": 50,
        "plan_hold_chars": 80,
        "index_summary_chars": 200,
        "index_item_chars": 80,
        "relation_item_chars": 30,
        "hop_neighbors": 8,
        "proposal_content_chars": 80,
        "proposal_window_lines": 3,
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


WEB_SEARCH = {
    "model": "openai/gpt-5",
    "prompt": "web/search",
    "engine": "native",
    "mode": "fast",
    "max_results": 5,
    "searches_per_turn": 1,
    "query_chars": 100,
    "timeout_seconds": 20,
}

TITLE = {
    "model": "openai/gpt-5",
    "effort": "none",
    "prompt": "chat/title",
    "timeout_seconds": 10,
    "output_token_limit": 64,
}


def chat_policy(**profiles: dict[str, object]) -> ChatPolicy:
    """profile 을 안 주면 조건 없는 것 하나입니다. 범위로 고르는 것은 정책 테스트가 봅니다."""
    return ChatPolicy.model_validate(
        {
            "limits": LIMITS,
            "providers": PROVIDERS,
            "profiles": profiles or {"chat": profile()},
            "web_search": WEB_SEARCH,
            "title": TITLE,
        }
    )


def profile(**overrides: object) -> dict[str, object]:
    return {
        "orchestrator": {"model": "openai/gpt-5", "prompt": "chat/scoped"},
        **overrides,
    }


RUN_LEASE = load_policies().meeting_analysis.lease_seconds
"""배포와 같은 회의 분석 실행 담당(초)입니다."""

MAX_CONTEXT_SEGMENTS = load_policies().live.max_context_segments
"""배포와 같은 폭입니다. 넓게 주면 shortlist 와 렌더 입력이 실제보다 넓어집니다."""

LANE = load_policies().lane
"""배포와 같은 실시간 lane 예산입니다. 테스트가 따로 정하면 실제와 다른 조건이 됩니다."""

TOOLS = load_policies().tools
"""배포와 같은 외부 도구 상한입니다."""


def transport(handler: Any = None) -> Transport:
    """배포와 같은 상한을 쥔 외부 호출 자리입니다. `handler` 로 응답을 갈아끼웁니다."""
    return Transport(TOOLS.http_timeout_seconds, handler)


PHRASES = load_policies().phrases
"""배포와 같은 한국어 모델 입력 문구입니다."""


def tool_deps(**fields: Any) -> ToolDeps:
    """도구가 무는 것입니다. 테스트가 안 쓰는 창구는 비워 둡니다."""
    return ToolDeps(
        **{
            "search": None,
            "external": transport(),
            "knowledge": None,
            "graph": None,
            "external_writes": False,
            "proposals": None,
            "phrases": PHRASES,
            **fields,
        }
    )


RENDERING = load_policies().chat.limits.rendering
TURN = load_policies().chat.limits
"""배포와 같은 렌더링 예산입니다."""

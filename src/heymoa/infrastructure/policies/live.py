from heymoa.application.policies.nodes import Effort, NodeSpec

__all__ = [
    "LIVE_CONTEXT_NODE",
    "MAX_CONTEXT_SEGMENTS",
    "LIVE_MAX_COMPLETION_TOKENS",
    "LIVE_SERVICE_TIER",
    "configured_model_version",
]


MAX_CONTEXT_SEGMENTS = 40
"""batch 앞에 붙여 주는 이전 발화의 최대 개수입니다."""

LIVE_MAX_COMPLETION_TOKENS = 1024
"""실시간 구조화 응답이 reasoning tail로 8초 cycle을 넘지 않게 하는 상한입니다."""

LIVE_SERVICE_TIER = "priority"
"""8초 deadline을 지키기 위해 live OpenAI 요청에만 쓰는 처리 tier입니다.

**usage 키에 이 이름이 접두사로 붙습니다** — `priority_cache_read`. 캐시 토큰을 셀 때
`cache_read` 를 그대로 찾으면 언제나 0 입니다. `metrics.cache_tokens` 가 꼬리로 찾습니다.
"""


LIVE_CONTEXT_NODE = NodeSpec(
    model="gpt-5.6-luna",
    effort=Effort.NONE,
    prompt="live/context",
)
"""실시간 맥락 분류기의 배포 모델과 프롬프트 자리입니다.

**강도가 `none` 입니다.** 추론을 끕니다.

`low` 로 재봤을 때 `reasoning_tokens` 가 0 이었습니다 — 이 판단에는 애초에 추론 토큰을 안
쓰고 있었습니다. 그래서 사고가 일어나는 자리는 출력 스키마의 `analysis` 필드 하나뿐이고,
프롬프트가 거기에 무엇을 쓸지 지시합니다. 추론을 켜 두면 같은 일을 두 곳에서 하면서
보이지 않는 쪽에 돈을 냅니다.

실측(같은 표본 628 cycle)에서 `none` 이 `low` 보다 검출 14%, 델타 15% 많고 지연 11% 낮았습니다.
많이 내는 게 좋은 것인지는 품질 척도가 있어야 정해지므로, 그것은 열린 질문으로 둡니다.

`minimal` 은 이 모델이 안 받습니다 — `none`·`low`·`medium`·`high`·`xhigh`·`max` 입니다.
"""


def configured_model_version(spec: NodeSpec) -> str:
    """실제로 조립한 모델 이름과 추론 강도를 함께 기록합니다."""
    return f"{spec.model}/{spec.effort.value}"

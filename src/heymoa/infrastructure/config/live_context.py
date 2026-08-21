from heymoa.application.policies.nodes import Effort, NodeSpec

__all__ = ["LIVE_CONTEXT_NODE", "configured_model_version"]


LIVE_CONTEXT_NODE = NodeSpec(
    model="gpt-5.6-luna",
    effort=Effort.LOW,
    prompt="live/context-classifier",
)
"""실시간 맥락 분류기의 배포 모델과 프롬프트 자리입니다."""


def configured_model_version(spec: NodeSpec) -> str:
    """실제로 조립한 모델 이름과 추론 강도를 함께 기록합니다."""
    return f"{spec.model}/{spec.effort.value}"

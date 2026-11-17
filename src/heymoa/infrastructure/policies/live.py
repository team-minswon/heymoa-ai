from heymoa.application.policies.nodes import NodeSpec

__all__ = ["configured_model_version"]


def configured_model_version(spec: NodeSpec) -> str:
    """조립한 모델 이름과 추론 강도를 `모델/강도` 로 이어 붙입니다."""
    return f"{spec.model}/{spec.effort.value}"

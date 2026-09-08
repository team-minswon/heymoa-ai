from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import Capability, NodeSpec

__all__ = ["MeetingAnalysisPolicy", "require_input_budget", "MeetingInputTooLargeError"]


class MeetingInputTooLargeError(ValueError):
    pass


class MeetingCall(NodeSpec):
    timeout_seconds: float = Field(gt=0)

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class MeetingAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_input_characters: int = Field(gt=0)
    relations: MeetingCall
    evaluation: MeetingCall


def require_input_budget(rendered: str, policy: MeetingAnalysisPolicy) -> None:
    """전체 입력이 한도를 넘으면 자르지 않고 거절합니다. 토큰 용량 보증은 아닙니다."""
    if len(rendered) > policy.max_input_characters:
        raise MeetingInputTooLargeError("회의 전체 입력이 처리 한도를 넘었습니다")

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import Capability, NodeSpec

__all__ = [
    "ProjectAnalysisPolicy",
    "ProjectInputTooLargeError",
    "require_input_budget",
]


class ProjectInputTooLargeError(ValueError):
    pass


class ProjectCall(NodeSpec):
    timeout_seconds: float = Field(gt=0)

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class ProjectAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_input_characters: int = Field(gt=0)
    lease_seconds: float = Field(gt=0)
    """갱신 정책이 없는 실행 소유자의 담당입니다(운영은 항상 `analysis_queue.lease_renewal`). 시작 때 한 번 적고
    늘리지 않으므로 호출 하나의 기한에 보관 쓰기 여유를 더한 길이여야 합니다. 지난 실행은 큐 재배달이
    끊긴 실행으로 넘겨받습니다. 갱신이 켜지면 `analysis_queue.lease_renewal` 의 TTL 을 씁니다."""
    concept_summary: ProjectCall

    @model_validator(mode="after")
    def _require_lease_beyond_call(self) -> "ProjectAnalysisPolicy":
        if self.lease_seconds <= self.concept_summary.timeout_seconds:
            raise ValueError("실행 담당이 개념 요약 호출 기한보다 길어야 합니다")
        return self


def require_input_budget(rendered: str, policy: ProjectAnalysisPolicy) -> None:
    """입력 전체가 한도를 넘으면 잘라내지 않고 거절합니다."""
    if len(rendered) > policy.max_input_characters:
        raise ProjectInputTooLargeError("프로젝트 전체 입력이 처리 한도를 넘었습니다")

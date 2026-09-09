from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import Capability, NodeSpec

__all__ = [
    "ProjectAnalysisPolicy",
    "ProjectCall",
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
    comparison: ProjectCall
    concept_summary: ProjectCall
    cross_project_links: ProjectCall


def require_input_budget(rendered: str, policy: ProjectAnalysisPolicy) -> None:
    """입력 전체가 한도를 넘으면 잘라내지 않고 거절합니다."""
    if len(rendered) > policy.max_input_characters:
        raise ProjectInputTooLargeError("프로젝트 전체 입력이 처리 한도를 넘었습니다")

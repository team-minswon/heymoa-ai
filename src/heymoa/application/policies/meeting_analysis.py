from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import Capability, NodeSpec

__all__ = [
    "MeetingAnalysisPolicy",
    "RelationGraphPolicy",
    "SummaryLimits",
    "require_input_budget",
    "MeetingInputTooLargeError",
]


class MeetingInputTooLargeError(ValueError):
    pass


class MeetingCall(NodeSpec):
    timeout_seconds: float = Field(gt=0)

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class RelationGraphPolicy(BaseModel):
    """관계 그래프의 차수 상한입니다. 목표가 아니라 한계선이고 실측으로 조입니다.

    출발 명제 하나가 같은 종류의 관계를 몇 개까지 가질 수 있는지입니다. 넘치면 우선순위(근거 겹침 →
    판단 → 발화 순)가 낮은 것부터 내립니다.
    """

    model_config = ConfigDict(frozen=True)

    max_progress_targets: int = Field(gt=0)
    """현황 보고 하나가 진행을 보고하는 결정·할 일·이슈 수."""
    max_supported_decisions: int = Field(gt=0)
    """인사이트 하나가 근거가 되는 결정 수."""
    max_agenda_memberships: int = Field(gt=0)
    """명제 하나가 속하는 안건 수. spec 이 다중 소속을 허용합니다."""
    max_resolvers: int = Field(gt=0)
    """이슈·질문 하나를 해결하거나 답하는 결정 수. 도착 명제 기준입니다."""
    max_explanations: int = Field(gt=0)
    """이슈·질문 하나의 원인·답이 되는 인사이트 수. 도착 명제 기준입니다."""


class SummaryLimits(BaseModel):
    """요약 서술의 개수·길이 상한입니다. 목표가 아니라 한계선이고 eval 로 조입니다.

    출력 스키마가 이 값을 읽어 모델에게 상한으로 보냅니다. 넘친 출력은 자르지 않고 거절합니다.
    """

    model_config = ConfigDict(frozen=True)

    max_lead_sentences: int = Field(gt=0)
    max_paragraph_sentences: int = Field(gt=0)
    max_sentence_characters: int = Field(gt=0)
    max_headline_characters: int = Field(gt=0)
    max_cluster_members: int = Field(gt=0)
    """이 수를 넘는 묶음은 모델이 주제로 나눌 수 있습니다. 단락 하나가 감당할 명제 수입니다."""


class MeetingAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_input_characters: int = Field(gt=0)
    relations: MeetingCall
    evaluation: MeetingCall
    summary: MeetingCall
    graph: RelationGraphPolicy
    summary_limits: SummaryLimits


def require_input_budget(rendered: str, policy: MeetingAnalysisPolicy) -> None:
    """전체 입력이 한도를 넘으면 자르지 않고 거절합니다. 토큰 용량 보증은 아닙니다."""
    if len(rendered) > policy.max_input_characters:
        raise MeetingInputTooLargeError("회의 전체 입력이 처리 한도를 넘었습니다")

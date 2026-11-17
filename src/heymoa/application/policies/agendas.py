from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["AgendaSettlePolicy", "RelationCandidatePolicy"]

_CALL_SLACK_SECONDS = 5.0
"""호출 한 번마다 지시문 조회와 예외 처리에 더하는 여유 시간(초)입니다."""


class RelationCandidatePolicy(BaseModel):
    """회의 중 관계 호출에서 새 명제마다 실을 후보를 고르는 규칙입니다."""

    model_config = ConfigDict(frozen=True)

    sources: frozenset[ProposalKind]
    """검색 후보의 출발이 될 수 있는 종류입니다."""
    targets: frozenset[ProposalKind]
    """검색 후보의 도착이 될 수 있는 종류입니다."""
    near_sequences: int = Field(ge=0)
    """근거 발화가 이 순번 거리 안에 있으면 같은 창 가산을 줍니다."""
    agenda_groups: int = Field(ge=0)
    """직전 안건 가운데 새 명제와 가까운 안건 몇 개의 소속 명제를 후보로 싣습니다."""
    retrieved: int = Field(ge=0)
    """나머지 후보 가운데 가중치 합 상위 몇 개를 싣습니다."""
    max_candidates: int = Field(gt=0)
    """새 명제 하나에 싣는 후보 전체의 상한입니다."""
    semantic_weight: float
    """풀 안에서 정규화한 의미 유사도의 가중치입니다."""
    distance_weight: float
    """풀 안에서 정규화한 근거 위치(늦을수록 큼)의 가중치입니다."""
    near_bonus: float
    """같은 창 가산입니다."""
    kind_bonus: dict[ProposalKind, float]
    """후보 종류별 가산입니다."""


class AgendaSettlePolicy(BaseModel):
    """회의 중 연결(안건·관계)과 회의 뒤 확정의 주기·입력·호출 값입니다."""

    model_config = ConfigDict(frozen=True)

    every_batches: int = Field(gt=0)
    """처리한 묶음이 이만큼 쌓일 때마다 회의 중 안건 확정을 한 번 합니다."""
    relation_every_batches: int = Field(gt=0)
    """처리한 묶음이 이만큼 쌓일 때마다 회의 중 관계 연결을 한 번 합니다."""
    fresh_until_proposals: int = Field(ge=0)
    """열린 명제가 이보다 적으면 출발점 없이 새로 확정합니다."""
    representatives: int = Field(gt=0)
    """증분 확정에서 안건마다 싣는 최근 소속 명제 수입니다."""
    empty_attempts: int = Field(gt=0)
    """안건·소속이 빈 답을 실패로 보고 다시 부르는 횟수의 상한입니다."""
    lease_seconds: float = Field(gt=0)
    """회의 하나를 맡는 담당의 만료 시간(초)입니다."""
    poll_seconds: float = Field(gt=0)
    live: MeetingCall
    """회의 중 안건 확정 호출입니다. 직전 결과와 대표 명제만 봅니다."""
    relation: MeetingCall
    """회의 중 관계 호출입니다. 새 명제와 그 후보만 봅니다."""
    closing: MeetingCall
    """회의 끝 마무리의 안건 호출입니다. 전사 전체와 열린 명제 전부를 봅니다."""
    relation_candidates: RelationCandidatePolicy
    final: MeetingCall
    """회의 뒤 확정 호출입니다."""
    handoff_wait_seconds: float = Field(ge=0)
    """회의 뒤 확정이 실시간 lane 의 끝 마무리를 기다리는 시간(초)입니다. 마무리가 오면 확정 호출을 건너뜁니다."""
    final_budget_seconds: float = Field(gt=0)
    """회의 뒤 확정이 재시도까지 쓸 수 있는 시간(초)입니다. 넘으면 회의 중 안건으로 물러섭니다."""

    @model_validator(mode="after")
    def _require_lease_beyond_settle(self) -> "AgendaSettlePolicy":
        """담당 기한이 연결 호출 중 가장 긴 쪽을 재시도까지 다 부른 시간보다 긴지 확인합니다."""
        slowest = max(c.timeout_seconds for c in (self.live, self.relation, self.closing))
        if self.lease_seconds <= (slowest + _CALL_SLACK_SECONDS) * self.empty_attempts:
            raise ValueError("회의 중 연결 담당이 연결 호출 중 가장 긴 쪽의 최악보다 길어야 합니다")
        return self

    @model_validator(mode="after")
    def _require_budget_fits_one_call(self) -> "AgendaSettlePolicy":
        """회의 뒤 확정 예산이 호출 한 번의 상한 이상인지 확인합니다."""
        if self.final_budget_seconds < self.final.timeout_seconds:
            raise ValueError("회의 뒤 확정 예산이 호출 한 번의 상한보다 짧습니다")
        return self

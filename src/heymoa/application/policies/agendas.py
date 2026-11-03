from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["AgendaSettlePolicy", "RelationCandidatePolicy"]

_CALL_SLACK_SECONDS = 5.0
"""호출 한 번마다 지시문 조회·예외 처리에 드는 여유입니다. 없으면 마지막 재시도가 제 시간을 다 못 받습니다."""


class RelationCandidatePolicy(BaseModel):
    """회의 중 관계 호출에 새 명제마다 실을 후보의 규칙입니다.

    값은 병렬 트랙 실험(exp/live-link, 21회의)의 채택값이고, 관계 종류를 넓히거나 리트리버를 다시 재면 바꿀 자리라
    정책으로 둡니다.
    """

    model_config = ConfigDict(frozen=True)

    sources: frozenset[ProposalKind]
    """검색 후보의 출발이 될 수 있는 종류입니다."""
    targets: frozenset[ProposalKind]
    """검색 후보의 도착이 될 수 있는 종류입니다. 실제 관계별 끝점은 RelationPolicy가 정합니다."""
    near_sequences: int = Field(ge=0)
    """근거 발화가 이만큼 안에 있으면 같은 창 가산을 줍니다."""
    agenda_groups: int = Field(ge=0)
    """직전 안건 가운데 새 명제와 가까운 몇 개의 소속을 후보로 싣습니다."""
    retrieved: int = Field(ge=0)
    """그 밖에서 가중치 합 상위 몇 개를 싣습니다."""
    max_candidates: int = Field(gt=0)
    """새 명제 하나에 싣는 후보 전체의 상한입니다. 같은 창·안건 소속이 넘치는 구간에서 입력을 묶는 안전선입니다."""
    semantic_weight: float
    """풀 안에서 정규화한 의미 유사도의 가중치입니다."""
    distance_weight: float
    """풀 안에서 정규화한 근거 위치(늦을수록 큼)의 가중치입니다."""
    near_bonus: float
    """같은 창 가산입니다."""
    kind_bonus: dict[ProposalKind, float]
    """후보 종류별 가산입니다. 리트리버 분석에서 인사이트가 이유로 이어지는 일이 많았습니다."""


class AgendaSettlePolicy(BaseModel):
    """회의 중 연결(안건·관계)과 회의 뒤 확정의 주기·입력·호출 사양입니다.

    값은 실시간 안건 실험(APP-1054)의 채택값에서 왔고, 운영 계측을 보며 바꿀 자리라 정책으로 둡니다.
    """

    model_config = ConfigDict(frozen=True)

    every_batches: int = Field(gt=0)
    """처리한 묶음이 이만큼 쌓일 때마다 회의 중 안건 확정을 한 번 합니다."""
    relation_every_batches: int = Field(gt=0)
    """처리한 묶음이 이만큼 쌓일 때마다 회의 중 관계 연결을 한 번 합니다. 안건 주기와 따로 잽니다."""
    fresh_until_proposals: int = Field(ge=0)
    """열린 명제가 이보다 적으면 출발점 없이 새로 확정합니다. 회의 초반에 잘게 쪼갠 결이 굳는 것을 막습니다."""
    representatives: int = Field(gt=0)
    """증분 확정에서 안건마다 싣는 최근 소속 명제 수입니다."""
    empty_attempts: int = Field(gt=0)
    """안건·소속이 빈 답을 실패로 보고 다시 부르는 횟수의 상한입니다."""
    lease_seconds: float = Field(gt=0)
    """회의 하나를 맡는 담당 잡기의 만료입니다. 연결 호출 중 가장 긴 쪽을 빈 답 재시도까지 다 부른 시간보다 길어야 합니다."""
    cancel_grace_seconds: float = Field(gt=0)
    """종료로 끊긴 연결이 담당을 줄여 두는 기한입니다. 끊긴 쪽의 남은 checkpoint 기록이 끝날 만큼이면 되고,
    길수록 배포 때 회의 중 안건이 그만큼 멈춥니다."""
    poll_seconds: float = Field(gt=0)
    live: MeetingCall
    """회의 중 안건 확정 호출입니다. 직전 결과와 대표 명제만 봅니다. 관계 호출과 병렬로 돌아 추론을 쓰지 않습니다."""
    relation: MeetingCall
    """회의 중 관계 호출입니다. 새 명제와 그 후보만 봅니다."""
    closing: MeetingCall
    """회의 끝 마무리의 안건 호출입니다. 증분 대신 전사 전체와 열린 명제 전부를 봅니다. 호출 수는 회의 중과 같고
    입력만 다릅니다(안건 트랙 실험: 증분 85% 대 끝에서 전사 전체 한 번 90%)."""
    relation_candidates: RelationCandidatePolicy
    final: MeetingCall
    """회의 뒤 확정 호출입니다. 회의 중 호출과 지시문은 같아도 시한·추론 강도를 따로 둡니다."""
    handoff_wait_seconds: float = Field(ge=0)
    """회의 뒤 확정이 실시간의 끝 마무리(server 안건 행이 회의 끝까지 반영)를 기다리는 시간입니다. 오면 확정 호출을
    건너뜁니다. server 가 끝난 노트의 안건 쓰기를 받기 전(APP-1116)에는 0 으로 둡니다."""
    final_budget_seconds: float = Field(gt=0)
    """회의 뒤 마지막 확정이 재시도까지 쓸 수 있는 시간입니다. 넘기면 회의 중 안건으로 물러섭니다.

    확정 뒤의 해석·대조가 회의 분석 실행 기한 안에 들어가야 해서 재시도 전부보다 짧을 수 있습니다.
    """

    @model_validator(mode="after")
    def _require_lease_beyond_settle(self) -> "AgendaSettlePolicy":
        """담당이 확정 도중에 풀리면 다른 태스크가 같은 회의를 다시 확정합니다."""
        slowest = max(c.timeout_seconds for c in (self.live, self.relation, self.closing))
        if self.lease_seconds <= (slowest + _CALL_SLACK_SECONDS) * self.empty_attempts:
            raise ValueError("회의 중 연결 담당이 연결 호출 중 가장 긴 쪽의 최악보다 길어야 합니다")
        return self

    @model_validator(mode="after")
    def _require_budget_fits_one_call(self) -> "AgendaSettlePolicy":
        """한 번도 끝까지 못 부르는 예산이면 회의 뒤 확정이 늘 물러섭니다."""
        if self.final_budget_seconds < self.final.timeout_seconds:
            raise ValueError("회의 뒤 확정 예산이 호출 한 번의 상한보다 짧습니다")
        return self

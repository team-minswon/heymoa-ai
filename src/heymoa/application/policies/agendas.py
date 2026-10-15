from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.meeting_analysis import MeetingCall

__all__ = ["AgendaSettlePolicy"]

_CALL_SLACK_SECONDS = 5.0
"""호출 한 번마다 지시문 조회·예외 처리에 드는 여유입니다. 없으면 마지막 재시도가 제 시간을 다 못 받습니다."""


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
    """회의 하나를 맡는 담당 잡기의 만료입니다. 회의 중 두 호출 중 긴 쪽을 빈 답 재시도까지 다 부른 시간보다 길어야 합니다."""
    poll_seconds: float = Field(gt=0)
    live: MeetingCall
    """회의 중 안건 확정 호출입니다. 직전 결과와 대표 명제만 봅니다. 관계 호출과 병렬로 돌아 추론을 쓰지 않습니다."""
    relation: MeetingCall
    """회의 중 관계 호출입니다. 새 명제와 그 후보만 봅니다."""
    final: MeetingCall
    """회의 뒤 확정 호출입니다. 회의 중 호출과 지시문은 같아도 시한·추론 강도를 따로 둡니다."""
    final_budget_seconds: float = Field(gt=0)
    """회의 뒤 마지막 확정이 재시도까지 쓸 수 있는 시간입니다. 넘기면 회의 중 안건으로 물러섭니다.

    확정 뒤의 해석·대조가 회의 분석 실행 기한 안에 들어가야 해서 재시도 전부보다 짧을 수 있습니다.
    """

    @model_validator(mode="after")
    def _require_lease_beyond_settle(self) -> "AgendaSettlePolicy":
        """담당이 확정 도중에 풀리면 다른 태스크가 같은 회의를 다시 확정합니다."""
        slowest = max(self.live.timeout_seconds, self.relation.timeout_seconds)
        if self.lease_seconds <= (slowest + _CALL_SLACK_SECONDS) * self.empty_attempts:
            raise ValueError("회의 중 연결 담당이 두 호출 중 긴 쪽의 최악보다 길어야 합니다")
        return self

    @model_validator(mode="after")
    def _require_budget_fits_one_call(self) -> "AgendaSettlePolicy":
        """한 번도 끝까지 못 부르는 예산이면 회의 뒤 확정이 늘 물러섭니다."""
        if self.final_budget_seconds < self.final.timeout_seconds:
            raise ValueError("회의 뒤 확정 예산이 호출 한 번의 상한보다 짧습니다")
        return self

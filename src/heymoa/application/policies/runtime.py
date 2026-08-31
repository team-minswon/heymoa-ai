"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["DatabasePolicy", "LiveLanePolicy", "PromptFetchPolicy"]


class DatabasePolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    pool_size: int = Field(gt=0)
    max_overflow: int = Field(ge=0)

    @property
    def capacity(self) -> int:
        """한 프로세스가 동시에 쥘 수 있는 커넥션 수입니다.

        **명시합니다.** 실시간 lane 의 동시 실행 상한이 이 값에서 나오는데, 라이브러리
        기본값에 기대면 그쪽이 바뀔 때 상한이 조용히 무의미해집니다.
        """
        return self.pool_size + self.max_overflow


class LiveLanePolicy(BaseModel):
    """실시간 lane 이 언제 얼마나 끄는가입니다."""

    model_config = ConfigDict(frozen=True)

    max_concurrency: int = Field(gt=0)
    """한 tick 이 동시에 끄는 회의 수입니다. **회의 수이지 커넥션 수가 아닙니다** —
    회의 하나가 advisory lock 을 cycle 내내 쥐고 그 안에서 원장 쓰기가 하나 더 씁니다.

    **커넥션 풀이 지배 변수라 조립에서 한 번 더 잘립니다.** 풀보다 큰 값을 줘도 상한이
    무의미해지지 않게 하려는 것입니다.
    """

    safe_concurrency: int = Field(gt=0)
    """커넥션 풀이 감당하는 회의 수입니다. 위 값이 이보다 크면 조립에서 여기까지 잘립니다.

    **정확히 얼마여야 할 이유는 없습니다.** 남는 몫이 채팅·분석에 모자라기 시작하면
    내리고, 회의가 줄서서 밀리기 시작하면 풀과 함께 올립니다. 풀이 감당하는지는
    manifest 가 대조합니다.
    """

    token_threshold: int = Field(gt=0)
    time_threshold_seconds: float = Field(gt=0)
    poll_interval_seconds: float = Field(gt=0)


class PromptFetchPolicy(BaseModel):
    """Langfuse 에서 프롬프트를 당겨올 때의 상한입니다. 넘으면 코드에 담긴 fallback 으로 돕니다."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: float = Field(gt=0)
    max_retries: int = Field(ge=0)

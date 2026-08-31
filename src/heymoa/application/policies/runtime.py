"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["DatabasePolicy", "IndexingPolicy", "LiveLanePolicy", "PromptFetchPolicy"]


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

    **조립이 커넥션 풀에 맞춰 한 번 더 자릅니다.** 여기 큰 값을 줘도 상한이 무의미해지지
    않게 하려는 것입니다.
    """

    token_threshold: int = Field(gt=0)
    time_threshold_seconds: float = Field(gt=0)
    poll_interval_seconds: float = Field(gt=0)


class IndexingPolicy(BaseModel):
    """전사를 어떻게 쪼개 색인하나입니다."""

    model_config = ConfigDict(frozen=True)

    max_chunk_size: int = Field(gt=0)
    """색인 조각의 토큰 상한입니다. 임베딩 모델이 바뀌면 같이 봅니다."""


class PromptFetchPolicy(BaseModel):
    """Langfuse 에서 프롬프트를 당겨올 때의 상한입니다. 넘으면 코드에 담긴 fallback 으로 돕니다."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: int = Field(gt=0)
    max_retries: int = Field(ge=0)

"""제한 재시도 예산과 지수 백오프 규칙입니다."""

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["RetryPolicy"]


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(gt=0)
    initial_backoff_seconds: float = Field(ge=0)
    max_backoff_seconds: float = Field(ge=0)

    def delay(self, attempt: int) -> float:
        """`attempt` 번째 시도가 실패한 뒤 쉬는 시간(초)입니다. 두 배씩 늘다가 상한에서 멈춥니다."""
        grown: float = self.initial_backoff_seconds * 2.0 ** (attempt - 1)
        return min(grown, self.max_backoff_seconds)

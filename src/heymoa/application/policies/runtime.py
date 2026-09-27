"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "FEED_PAGE_MAX_LIMIT",
    "ProposalChangePolicy",
    "DatabasePolicy",
    "IndexingPolicy",
    "LiveLanePolicy",
    "PromptFetchPolicy",
    "ServerReadRetryPolicy",
    "ToolsPolicy",
]


class DatabasePolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    live_pool_share: int = Field(gt=0)
    """실시간 lane 이 커넥션 풀에서 가져갈 수 있는 몫의 역수입니다.

    회의 하나가 최대 둘을 씁니다 — advisory lock 을 cycle 내내 쥐고, 그 안에서 원장
    쓰기가 하나 더. 나머지가 채팅·분석 몫으로 남습니다.
    """

    analysis_pool_share: int = Field(default=3, ge=2)
    """회의·프로젝트 분석이 함께 점유할 잠금 연결 몫의 역수입니다.

    최소 2로 상태 조회 연결을 남깁니다. 분석 부하와 다른 경로의 연결 사용량을 보고 조정합니다."""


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

    cycle_deadline_seconds: float = Field(gt=0)
    """회의 하나의 cycle 상한입니다. **모델 호출을 포함한 전체를 자릅니다** —
    넘으면 예외가 아니라 durable 전이를 되돌리고, 다음 cycle 이 같은 구간을 다시 잡습니다."""

    reconciliation_seconds: float = Field(gt=0)
    """되돌림을 원장에 남기는 데 주는 상한입니다. 취소가 와도 이 구간은 끝까지 갑니다."""

    unit_record_seconds: float = Field(gt=0)
    """표준 단위 기록에 주는 상한입니다. insert 하나라 ~ms 이고, 넘으면 기록만 실패로
    접히고 apply 결과는 그대로 섭니다."""

    max_unlisted_skips: int = Field(ge=0)
    """목록에 없는 회의를 빈 답 뒤에 몇 tick 까지 건너뛰나입니다. 녹음이 멈춘 회의가 여기 걸립니다.

    빈 답이 이어지면 1·3·7… 로 늘리다 이 값에서 멈춥니다.

    깨우는 것은 discovery 입니다 — 녹음이 다시 시작되거나 회의가 끝나면 목록에 다시 오릅니다.
    이 폴링이 받아내는 것은 목록의 종료 창(server `recently-ended-window`)을 놓친 종료뿐입니다."""

    max_republish_failures: int = Field(gt=0)
    """같은 attempt 를 몇 번까지 다시 밀어 보나입니다. 넘으면 그 구간을 포기하고
    전진시킵니다 — 미해결 attempt 가 남으면 그 note 의 다음 batch 가 영원히 안 시작합니다."""


class IndexingPolicy(BaseModel):
    """전사와 후보를 어떻게 색인하고 되읽나입니다."""

    model_config = ConfigDict(frozen=True)

    max_chunk_size: int = Field(gt=0)
    """색인 조각의 토큰 상한입니다. 임베딩 모델이 바뀌면 같이 봅니다."""

    timeout_seconds: float = Field(gt=0)
    """색인이 늘어져도 이만큼만 기다립니다. 넘으면 요약은 나가고 그 노트만 검색에서 빠집니다."""

    revival_batches: int = Field(gt=0)
    """되살리기에 볼 과거 배치 수입니다.

    **상한이 없으면 축이 아니라 전역 재정렬이 됩니다.** 한 번이라도 배치에 실린 후보가
    전부 순위를 받으면 RRF 에서 이 축이 나머지를 희석합니다. 가장 닮은 순간 몇 개만 봅니다.
    """


class PromptFetchPolicy(BaseModel):
    """Langfuse 에서 프롬프트를 당겨올 때의 상한입니다. 넘으면 코드에 담긴 fallback 으로 돕니다."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: int = Field(gt=0)
    max_retries: int = Field(ge=0)

    audit_interval_seconds: int = Field(gt=0)
    """코드와 production 프롬프트가 갈렸는지 보는 주기입니다.

    **첫 점검을 한 주기 미룹니다.** 배포는 헬스체크를 통과한 뒤에 프롬프트를 올려서,
    기동 직후에 대조하면 정상 배포마다 갈렸다고 웁니다.
    """


class ServerReadRetryPolicy(BaseModel):
    """AI가 App Server 자료를 읽을 때의 제한 재시도 예산입니다."""

    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(gt=0)
    initial_backoff_seconds: float = Field(ge=0)
    max_backoff_seconds: float = Field(ge=0)


FEED_PAGE_MAX_LIMIT = 500
"""계약이 정한 후보 피드 `limit` 의 상한입니다. **넘겨 두면 그 회의가 섭니다** —
요청이 나가기 직전에 계약 위반으로 끊겨서, 활성 회의를 처음 처리할 때에야 드러납니다."""


class ProposalChangePolicy(BaseModel):
    """후보 피드를 한 주기에 얼마나 받나입니다."""

    model_config = ConfigDict(frozen=True)

    page_limit: int = Field(gt=0, le=FEED_PAGE_MAX_LIMIT)
    """한 번에 받는 행 수입니다. 계약이 1..500 으로 못박은 값이라 넘게 적으면 기동이 막힙니다."""

    max_pages: int = Field(gt=0)
    """한 주기에 한 회의가 받는 페이지 수입니다. **백필이 다른 회의를 굶기지 않게
    자릅니다.** 못 끝낸 나머지는 커서가 남아 다음 주기가 이어 받습니다."""

    embedding_batch: int = Field(gt=0)
    """한 주기에 한 회의가 채우는 임베딩 수입니다. 과금이라 몰아치지 않습니다."""

    max_concurrency: int = Field(gt=0)
    """한 주기에 동시에 받는 회의 수입니다.

    차례로 돌면 한 회의의 임베딩 왕복이 뒤 회의의 커서 전진을 전부 막습니다. 상한이 없으면
    회의 수만큼 임베딩 호출이 한꺼번에 나가 provider 상한(429)에 걸립니다."""

    max_idle_skips: int = Field(ge=0)
    """변경이 없는 회의를 몇 주기까지 건너뛰나입니다.

    빈 답이 이어지면 건너뛰는 주기를 1·3·7… 로 늘리다 이 값에서 멈춥니다. 5초 주기에서
    11 이면 한 회의를 60초에 한 번 묻습니다. 0 이면 매 주기 묻습니다. dispatch 가 전사를
    더 처리했거나 남이 커서를 옮기면 곧바로 원래 주기로 돌아옵니다."""

    max_suppressed: int = Field(gt=0)
    """로그 접기 상태를 담아 둘 회의 수입니다. **상한이 없으면 회의 수에 비례해 늡니다** —
    넘으면 오래 넣은 것부터 버리고, 밀려난 회의는 다음 실패를 한 번 더 낼 뿐입니다."""


class ToolsPolicy(BaseModel):
    """외부 provider(Linear·GitHub)를 부를 때의 상한입니다."""

    model_config = ConfigDict(frozen=True)

    http_timeout_seconds: float = Field(gt=0)
    """한 번의 외부 호출 상한입니다. 넘으면 그 도구만 실패로 접히고 턴은 이어집니다."""

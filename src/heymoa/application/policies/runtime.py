"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "BatchGatePolicy",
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


class BatchGatePolicy(BaseModel):
    """배치를 언제 세우나입니다. 토큰이 차거나 가장 이른 발화가 이만큼 기다리면 섭니다."""

    model_config = ConfigDict(frozen=True)

    token_threshold: int = Field(gt=0)
    time_threshold_seconds: float = Field(gt=0)


class LiveLanePolicy(BaseModel):
    """실시간 lane 이 언제 얼마나 끄는가입니다."""

    model_config = ConfigDict(frozen=True)

    max_concurrency: int = Field(gt=0)
    """한 tick 이 동시에 끄는 회의 수입니다. **회의 수이지 커넥션 수가 아닙니다** —
    회의 하나가 advisory lock 을 cycle 내내 쥐고 그 안에서 원장 쓰기가 하나 더 씁니다.

    **조립이 커넥션 풀에 맞춰 한 번 더 자릅니다.** 여기 큰 값을 줘도 상한이 무의미해지지
    않게 하려는 것입니다.
    """

    gate: BatchGatePolicy
    """관계를 끈 배포의 게이트입니다(ADR 2026-09-29)."""

    gate_with_relations: BatchGatePolicy
    """관계를 켠 배포의 게이트입니다. 도착 명제마다 관계 호출이 하나라 배치를 작게 세웁니다.
    **둘 중 무엇을 쓸지는 조립이 관계 스위치로 고릅니다** — 사람이 스위치와 게이트를 따로 맞추지 않게 하려는 것입니다."""

    poll_interval_seconds: float = Field(gt=0)

    consume_events: bool
    """서버가 발행하는 스트림(`heymoa:live:{noteId}`)으로 깨어나는가입니다. 끄면 정합성 폴링만
    돌고, 그때 폴링 주기는 `poll_interval_seconds` 입니다 — 지금과 같은 모양입니다."""

    reconcile_poll_seconds: float = Field(gt=0)
    """스트림을 켠 뒤 놓친 이벤트를 줍는 정합성 폴링의 주기입니다. 발행이 best-effort 라
    남기는 안전장치이지 깨우는 장치가 아닙니다. 배포 첫 주 실측으로 다시 잡습니다."""

    stale_claim_seconds: float = Field(gt=0)
    """다른 소비자가 쥔 채 이만큼 조용하면 죽은 것으로 보고 그 사건을 가져옵니다.
    모델 마감보다 길어야 살아 있는 소비자의 배치를 뺏지 않습니다."""

    delivery_limit: int = Field(gt=0)
    """한 배치를 몇 번까지 배달받나입니다. 넘으면 `FAILED` 로 로그에 옮기고 ack 해 그 노트의
    다음 배치를 막지 않습니다. 버리는 선이 아닙니다 — 정합성 폴링이 backoff 뒤 다시 넣습니다."""

    reprocess_backoff_seconds: float = Field(gt=0)
    reprocess_backoff_max_seconds: float = Field(gt=0)
    """`FAILED` 구간을 다시 넣기까지 기다리는 시간입니다. 재처리 회차마다 두 배로 늘고 상한에서
    멈춥니다. 잃지는 않되 독 배치 하나가 폴링마다 모델 호출을 만들지 않게 하는 값입니다."""

    model_timeout_seconds: float = Field(gt=0)
    """분류 호출 하나의 상한입니다. 마감은 호출에만 걸고 쓰기는 끝까지 갑니다.
    처리 지연 목표 p95 15 초는 지표이지 이 값이 아닙니다 — ADR 2026-09-28."""

    relation_timeout_seconds: float = Field(gt=0)
    """한 cycle 의 관계 판정 전체의 상한입니다. 도착 명제마다 판정 호출이 하나라 한 호출보다
    넉넉히 둡니다. 넘으면 끝난 도착의 관계는 남기고, 남은 도착은 다음 cycle 이 잇습니다. 끝난 회의는 색인 작업이
    `relation_catchup_rounds` 번씩 잇고, 한 번마다 이 상한을 씁니다."""

    relation_catchup_rounds: int = Field(gt=0)
    """색인 작업이 끝난 회의 하나에 한 주기 동안 관계 단계를 몇 번 돌리나입니다. 한 번에
    `max_arrivals` 만큼 묻습니다. 다 못 물으면 표시하지 않아 다음 주기가 잇고, 그동안 같은
    주기의 다른 회의와 임베딩 채우기가 한 번에 `relation_timeout_seconds` 씩 늦어집니다."""

    judge_timeout_seconds: float = Field(gt=0)
    """판정(Jev) 호출 하나의 상한입니다. 넘으면 전부 통과·관계 없음이고 lane 은 계속 돕니다."""

    embedding_batch: int = Field(gt=0)
    """색인 작업이 한 회의에 한 주기 동안 채우는 임베딩 수입니다. 과금이라 몰아치지 않습니다."""

    embedding_timeout_seconds: float = Field(gt=0)
    """한 회의의 임베딩 채우기에 주는 상한입니다. 넘으면 그만두고 다음 주기가 이어 채웁니다."""

    index_interval_seconds: float = Field(gt=0)
    """색인 작업의 주기입니다. 선별의 의미 축이 이만큼 늦게 새 명제를 봅니다."""

    index_notes_per_tick: int = Field(gt=0)
    """색인 작업이 한 주기에 보는 회의 수입니다. 남은 회의는 다음 주기가 봅니다."""

    judge_enabled: bool
    """새 명제를 판정 port 로 거르나입니다. 회의 본문이 판정 제공자로 나가므로 그 결정 전까지 끕니다."""

    unit_record_seconds: float = Field(gt=0)
    """표준 단위 기록에 주는 상한입니다. insert 하나라 ~ms 이고, 넘으면 기록만 실패로
    접히고 apply 결과는 그대로 섭니다."""

    max_unlisted_skips: int = Field(ge=0)
    """목록에 없는 회의를 빈 답 뒤에 몇 tick 까지 건너뛰나입니다. 녹음이 멈춘 회의가 여기 걸립니다.

    빈 답이 이어지면 1·3·7… 로 늘리다 이 값에서 멈춥니다.

    깨우는 것은 discovery 입니다 — 녹음이 다시 시작되거나 회의가 끝나면 목록에 다시 오릅니다.
    이 폴링이 받아내는 것은 목록의 종료 창(server `recently-ended-window`)을 놓친 종료뿐입니다."""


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


class ToolsPolicy(BaseModel):
    """외부 provider(Linear·GitHub)를 부를 때의 상한입니다."""

    model_config = ConfigDict(frozen=True)

    http_timeout_seconds: float = Field(gt=0)
    """한 번의 외부 호출 상한입니다. 넘으면 그 도구만 실패로 접히고 턴은 이어집니다."""

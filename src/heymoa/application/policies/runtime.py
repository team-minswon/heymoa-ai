"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "BatchGatePolicy",
    "ChatAdmissionPolicy",
    "ChatDrainPolicy",
    "DatabasePolicy",
    "IndexingPolicy",
    "LiveLanePolicy",
    "PromptFetchPolicy",
    "ServerReadRetryPolicy",
    "ToolsPolicy",
    "TurnLockPolicy",
]


class ChatAdmissionPolicy(BaseModel):
    """채팅 턴을 받을지입니다. 태스크 하나가 동시에 돌리는 턴의 상한과, 넘칠 때의 거절입니다.

    상한을 넘는 턴은 `202` 전에 429 `CAPACITY` 로 거절합니다. 받아 놓고 CPU 가 밀려 모든 턴의
    첫 글자가 늦어지는 것보다 다른 태스크로 가는 것이 낫습니다.
    """

    model_config = ConfigDict(frozen=True)

    max_running_turns: int = Field(default=12, gt=0)
    """태스크당 동시 턴 상한입니다. 연결 몫과 상관없습니다 — 턴 잠금이 연결을 안 쥐고, 검색은
    풀에서 짧게 빌립니다. 넘는 턴을 막는 까닭은 CPU 입니다(몰림 실험)."""

    wait_seconds: float = Field(default=0.0, ge=0)
    """자리가 없을 때 빌 때까지 기다리는 시간입니다. 턴이 여럿 돌면 하나가 끝나는 간격이
    짧아서, 이 안에 빈 자리가 거절보다 낫습니다. server 의 ai 호출 타임아웃보다 짧아야 합니다."""

    retry_after_seconds: int = Field(default=10, gt=0)
    """거절 응답의 `Retry-After` 입니다. 턴 하나의 길이쯤이면 그 사이 자리가 빕니다."""


class ChatDrainPolicy(BaseModel):
    """종료(SIGTERM) 때 도는 채팅 턴을 기다리는 상한입니다.

    ECS `stopTimeout`(Fargate 최대 120초) 안에 턴을 멈추고 자원을 닫아야 합니다. 못 닫고 SIGKILL 이 오면
    종료 프레임이 없어 server 가 5분 뒤에야 압니다. 값의 합은 `deploy/ecs/task-definition.json` 과 같이
    시험이 지킵니다.
    """

    model_config = ConfigDict(frozen=True)

    seconds: float = Field(default=95, gt=0)
    """이 시간까지 끝나지 않은 턴은 `SERVICE_RESTARTING` 종료 프레임을 쓰고 취소합니다."""

    settle_seconds: float = Field(default=5, gt=0)
    """취소한 턴이 종료 프레임을 쓰고 락을 놓을 때까지 기다리는 상한입니다. 넘으면 경고만 남기고 돌아갑니다."""


class DatabasePolicy(BaseModel):
    """태스크 하나가 DB 에 여는 연결의 예산입니다.

    **풀은 하나이고 기능별로 나누지 않습니다.** 분석 동시 수는 큐 일꾼 수, 실시간은 lane 의
    `max_concurrency`, 채팅은 입장 상한이 정합니다. 연결이 모자라면 풀 대기
    (`DB_POOL_TIMEOUT_SECONDS`)로 드러납니다.
    """

    model_config = ConfigDict(frozen=True)

    max_connections_per_task: int = Field(gt=0)
    """태스크 하나가 두 풀을 합쳐 여는 연결의 상한입니다. 태스크 수를 곱한 값에 서버 몫을 더해
    DB 가 버틸 연결 수 안에 들어야 합니다(`docs/design/serving.md`)."""

    pool_size: int = Field(gt=0)
    """일반 풀이 쉬는 동안 붙들어 두는 연결 수입니다(SQLAlchemy `pool_size`). 넘는 연결은 반납할 때 닫습니다."""

    max_overflow: int = Field(ge=0)
    """`pool_size` 를 넘어 바쁠 때 더 여는 연결 수입니다(SQLAlchemy `max_overflow`)."""

    checkpoint_share: int = Field(gt=0)
    """LangGraph checkpoint 풀의 크기입니다. 따로 된 풀이라 일반 풀 크기에 들지 않습니다.

    LangGraph 저장기가 인스턴스 잠금으로 쿼리를 한 줄로 세워, 태스크 하나에서 동시에 쓰는 연결은
    하나입니다. 나머지는 끊긴 연결을 바꿔 끼울 여유입니다."""

    checkpoint_statement_timeout_seconds: float = Field(gt=0)
    """checkpoint 쿼리 하나의 상한입니다. 넘으면 DB 가 그 쿼리를 끊고 그 턴만 실패합니다. 매달린
    쿼리가 풀 연결을 쥔 채 다른 채팅을 세우지 않게 합니다."""

    minimum_idle: int = Field(gt=0)
    """풀마다 쉬는 동안 붙들어 두는 연결 수입니다. 넘는 연결은 반납할 때 닫습니다.

    작으면 쉬는 DB 메모리가 줄고, 바쁠 때 연결을 여닫는 비용이 늡니다. 0 은 받지 않습니다 —
    일반 풀에서 0 은 상한이 없다는 뜻이 됩니다."""

    max_lifetime_seconds: float = Field(gt=0)
    """연결 하나를 이만큼 쓴 뒤 갈아끼웁니다. 오래 산 백엔드가 불린 메모리를 돌려받습니다."""

    @model_validator(mode="after")
    def _require_shares_within_budget(self) -> "DatabasePolicy":
        shares = self.engine_connections + self.checkpoint_share
        if shares > self.max_connections_per_task:
            raise ValueError(
                f"DB 연결 몫의 합({shares})이 태스크당 예산({self.max_connections_per_task})을 넘습니다"
            )
        return self

    @property
    def engine_connections(self) -> int:
        """일반 풀의 최대 연결 수입니다. checkpoint 를 뺀 몫의 합입니다."""
        return self.pool_size + self.max_overflow


class BatchGatePolicy(BaseModel):
    """배치를 언제 세우나입니다. 토큰이 차거나 가장 이른 발화가 이만큼 기다리면 섭니다."""

    model_config = ConfigDict(frozen=True)

    token_threshold: int = Field(gt=0)
    time_threshold_seconds: float = Field(gt=0)
    quiet_seconds: float | None = Field(default=None, gt=0)
    """발화가 이만큼 끊기면 시간 상한을 기다리지 않고 섭니다. 비우면 끕니다.

    회의마다 도는 cycle 은 하나라, 도는 동안 온 발화는 다음 배치로 모입니다(group commit).
    그래서 한가할 때는 말이 끊긴 곳에서 바로 서고, 말이 이어지면 시간·토큰 상한이 섭니다."""


class LiveLanePolicy(BaseModel):
    """실시간 lane 이 언제 얼마나 끄는가입니다."""

    model_config = ConfigDict(frozen=True)

    max_concurrency: int = Field(gt=0)
    """태스크 하나가 동시에 끄는 회의 수입니다. **회의 수이지 커넥션 수가 아닙니다** — cycle 은
    열린 시도를 짧은 쿼리로 열고 닫아 연결을 쥐지 않고, 시간의 대부분은 모델 호출입니다. 그래서
    상한은 DB 몫이 아니라 게이트웨이가 받는 동시 호출로 정합니다."""

    gate: BatchGatePolicy
    """배치 게이트입니다(ADR 2026-09-29). 관계 판정은 cycle 밖 흐름이라 관계 스위치와 무관합니다."""

    poll_interval_seconds: float = Field(gt=0)

    delivery_limit: int = Field(gt=0)
    """한 배치를 몇 번까지 바로 다시 드나입니다. 넘으면 `FAILED` 로 대기 칸에 옮기고 워터마크를
    전진시켜 그 노트의 다음 배치를 막지 않습니다. 버리는 선이 아닙니다 — 폴링이 backoff 뒤 다시 듭니다."""

    reprocess_backoff_seconds: float = Field(gt=0)
    reprocess_backoff_max_seconds: float = Field(gt=0)
    """`FAILED` 구간을 다시 들기까지 기다리는 시간입니다. 재처리 회차마다 두 배로 늘고 상한에서
    멈춥니다. 잃지는 않되 독 배치 하나가 폴링마다 모델 호출을 만들지 않게 하는 값입니다."""

    model_timeout_seconds: float = Field(gt=0)
    """분류 호출 하나의 상한입니다. 마감은 호출에만 걸고 쓰기는 끝까지 갑니다.
    처리 지연 목표 p95 15 초는 지표이지 이 값이 아닙니다 — ADR 2026-09-28."""

    attempt_stale_seconds: float = Field(gt=0)
    """열린 시도가 이보다 오래되면 연 태스크가 죽은 것으로 보고 회수합니다. **한 cycle 의 호출
    마감(분류·판정)을 다 덮게 둡니다.** cycle 이 이보다 길면 살아 있는 태스크의 시도를 남이
    회수합니다. 대가는 죽은 태스크의 회의가 이만큼 늦게 이어지는 것입니다."""

    relation_timeout_seconds: float = Field(gt=0)
    """관계 판정 호출 하나의 상한입니다. 넘으면 그 도착만 관계 없음으로 닫습니다. 분류 cycle 은
    관계를 기다리지 않으므로 이 값이 분류 지연에 들지 않습니다."""

    relation_ledger_seconds: float = Field(gt=0)
    """관계 흐름에서 판정 밖 한 단계(도착 모으기·이력 쓰기)의 상한입니다. 답하지 않는 이력 서버가
    그 회의의 관계 흐름을 끝없이 붙잡지 않게 합니다. 이력 서버가 느린 배포에서 늘립니다."""

    relation_max_concurrency: int = Field(gt=0)
    """관계 흐름 한 번이 동시에 부르는 판정 호출 수입니다. 도착이 많은 회의의 관계 지연과 게이트웨이
    동시 호출 사이에서 고릅니다."""

    relation_poll_seconds: float = Field(gt=0)
    """판정 안 받은 명제가 남은 회의를 찾는 주기입니다. 신호를 놓친 회의가 이만큼 늦게 이어집니다."""

    relation_notes_per_tick: int = Field(gt=0)
    """폴링 한 번이 띄우는 관계 흐름 수입니다. 남은 회의는 다음 주기가 봅니다."""

    relation_lease_seconds: float = Field(gt=0)
    """관계 흐름이 회의를 쥐는 임대 길이입니다. 흐름은 끝나면 놓으므로 이 값은 태스크가 죽었을 때
    그 회의의 관계가 멈추는 시간입니다. 흐름 한 번보다 짧으면 도는 중에 남이 넘겨받아 이력 충돌이 납니다."""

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


class TurnLockPolicy(BaseModel):
    """채팅 하나에서 턴 하나만 돌게 하는 잠금입니다. 잠금은 Valkey 키 하나이고 DB 연결을 쓰지 않습니다."""

    model_config = ConfigDict(frozen=True)

    hold_seconds: float = Field(gt=0)
    """잠금 한 번의 기한입니다. 늘리지 않으므로 턴 하나가 도는 상한보다 길어야 합니다. 프로세스가
    죽어 놓지 못한 잠금은 이만큼 뒤에 다음 턴이 가져갑니다."""

    wait_seconds: float = Field(gt=0)
    """같은 채팅의 앞 턴을 기다리는 상한입니다. 넘으면 이 턴이 실패합니다. server 가 조용한 턴을
    거두는 시간보다 짧아야 사용자에게 실패가 보입니다."""

    poll_initial_seconds: float = Field(gt=0)
    poll_max_seconds: float = Field(gt=0)
    """기다리는 동안 다시 잡아 보는 간격입니다. 처음 값에서 두 배씩 늘려 최대 값에서 멈춥니다."""

    turn_timeout_seconds: float = Field(gt=0)
    """턴 하나(기다림 포함)의 상한입니다. 잠금 기한을 늘리지 않으므로 기한보다 짧아야 합니다. 넘긴 턴은
    끊고 error 프레임을 냅니다 — 안 끊으면 기한이 지난 뒤 같은 채팅의 다음 턴과 겹칩니다."""

    @model_validator(mode="after")
    def _ends_before_hold(self) -> "TurnLockPolicy":
        if self.turn_timeout_seconds >= self.hold_seconds:
            raise ValueError("turn_timeout_seconds 는 hold_seconds 보다 짧아야 합니다")
        return self


class ToolsPolicy(BaseModel):
    """외부 provider(Linear·GitHub)를 부를 때의 상한입니다."""

    model_config = ConfigDict(frozen=True)

    http_timeout_seconds: float = Field(gt=0)
    """한 번의 외부 호출 상한입니다. 넘으면 그 도구만 실패로 접히고 턴은 이어집니다."""

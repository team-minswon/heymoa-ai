"""환경과 관계없이 쓰는 운영 값입니다."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.retry import RetryPolicy

__all__ = [
    "WRITE_PROTECT_SECONDS",
    "AnalysisQueuePolicy",
    "BatchGatePolicy",
    "ChatAdmissionPolicy",
    "ChatDrainPolicy",
    "IndexingPolicy",
    "LeaseRenewalPolicy",
    "LiveLanePolicy",
    "ServerReadRetryPolicy",
    "ToolsPolicy",
    "TurnLockPolicy",
    "TurnHeartbeatPolicy",
]

WRITE_PROTECT_SECONDS = 8.0
"""취소가 와도 승인된 외부 쓰기가 끝나기를 기다리는 상한(초)입니다. 배포 설정의 ECS `stopTimeout` 과 함께 움직입니다."""


class ChatAdmissionPolicy(BaseModel):
    """채팅 턴을 받을지 정합니다. 동시 턴 상한을 넘는 턴은 `202` 전에 429 `CAPACITY` 로 거절합니다."""

    model_config = ConfigDict(frozen=True)

    max_running_turns: int = Field(default=12, gt=0)
    """태스크 하나가 동시에 돌리는 턴의 상한입니다."""

    wait_seconds: float = Field(default=0.0, ge=0)
    """자리가 없을 때 빌 때까지 기다리는 시간(초)입니다. server 의 ai 호출 타임아웃보다 짧아야 합니다."""

    retry_after_seconds: int = Field(default=10, gt=0)
    """거절 응답의 `Retry-After` 값(초)입니다."""


class ChatDrainPolicy(BaseModel):
    """종료(SIGTERM) 때 도는 채팅 턴을 기다리는 상한입니다."""

    model_config = ConfigDict(frozen=True)

    seconds: float = Field(default=95, gt=0)
    """이 시간까지 끝나지 않은 턴은 `SERVICE_RESTARTING` 종료 프레임을 쓰고 취소합니다."""

    settle_seconds: float = Field(default=5, gt=0)
    """취소한 턴이 종료 프레임을 쓰고 잠금을 놓을 때까지 기다리는 상한(초)입니다. 넘으면 경고만 남깁니다."""


class LeaseRenewalPolicy(BaseModel):
    """실행 임대를 짧게 쥐고 주기마다 DB 시계로 늘리는 값입니다."""

    model_config = ConfigDict(frozen=True)

    ttl_seconds: float = Field(gt=0)
    """갱신 한 번이 쥐는 길이입니다."""

    every_seconds: float = Field(gt=0)
    """갱신 주기(초)입니다. 갱신을 두 번 놓쳐도 임대가 살아 있어야 합니다."""

    @property
    def unconfirmed_after_seconds(self) -> float:
        """마지막 갱신 성공 뒤 이만큼 지나도록 늘리지 못하면 실행을 멈춥니다."""
        return self.ttl_seconds - self.every_seconds

    @model_validator(mode="after")
    def _survives_two_missed_renewals(self) -> "LeaseRenewalPolicy":
        if self.every_seconds * 3 > self.ttl_seconds:
            raise ValueError("every_seconds × 3 은 ttl_seconds 이하여야 합니다")
        return self


class AnalysisQueuePolicy(BaseModel):
    """분석 큐(SQS) 호출의 값입니다."""

    model_config = ConfigDict(frozen=True)

    visibility_seconds: int = Field(gt=0)
    """가시성을 연장할 때 쓰는 길이(초)입니다. 큐의 기본 가시성과 같습니다."""

    extend_every_seconds: float = Field(gt=0)
    """처리하는 동안 이 주기로 가시성을 다시 늘립니다."""

    connect_timeout_seconds: float = Field(gt=0)
    read_timeout_seconds: float = Field(gt=0)
    """SQS 클라이언트의 시도 하나당 연결·읽기 시한(초)입니다. 읽기 시한은 수신 long poll 보다 길어야 합니다."""

    max_attempts: int = Field(gt=0)
    """SQS 클라이언트의 호출당 시도 횟수 상한입니다(첫 시도 포함)."""

    call_timeout_seconds: float = Field(gt=0)
    """연장 호출 한 번(재시도 포함)의 상한(초)입니다. 연장 주기보다 짧아야 합니다."""

    extend_failures_before_alert: int = Field(gt=0)
    """연장이 이만큼 연속 실패하면 ERROR 를 한 번 남깁니다."""

    lease_renewal: LeaseRenewalPolicy
    """실행 임대 갱신 값입니다. TTL 이 가시성에서 연장 주기를 뺀 것보다 짧아야 합니다."""

    @model_validator(mode="after")
    def _lease_ends_before_reappearing(self) -> "AnalysisQueuePolicy":
        margin = self.visibility_seconds - self.extend_every_seconds
        if self.lease_renewal.ttl_seconds >= margin:
            raise ValueError(
                "lease_renewal.ttl_seconds 는 visibility_seconds − extend_every_seconds 보다 짧아야 합니다"
            )
        return self

    @model_validator(mode="after")
    def _call_ends_before_next_extend(self) -> "AnalysisQueuePolicy":
        if self.call_timeout_seconds >= self.extend_every_seconds:
            raise ValueError("call_timeout_seconds 는 extend_every_seconds 보다 짧아야 합니다")
        return self

    @model_validator(mode="after")
    def _alert_before_reappearing(self) -> "AnalysisQueuePolicy":
        """연장 실패 알림이 메시지가 다시 보이기 전에 나가는지 확인합니다."""
        alert_at = (
            self.extend_every_seconds * self.extend_failures_before_alert
            + self.call_timeout_seconds
        )
        if alert_at >= self.visibility_seconds:
            raise ValueError(
                "extend_every_seconds × extend_failures_before_alert + call_timeout_seconds 는 "
                "visibility_seconds 보다 짧아야 합니다"
            )
        return self


class BatchGatePolicy(BaseModel):
    """배치를 세우는 조건입니다. 토큰이 차거나 가장 이른 발화가 이만큼 기다리면 섭니다."""

    model_config = ConfigDict(frozen=True)

    token_threshold: int = Field(gt=0)
    time_threshold_seconds: float = Field(gt=0)
    quiet_seconds: float | None = Field(default=None, gt=0)
    """발화가 이만큼 끊기면 시간 상한을 기다리지 않고 섭니다. 비우면 끕니다."""


class LiveLanePolicy(BaseModel):
    """실시간 lane 이 회의를 언제 얼마나 처리할지 정합니다."""

    model_config = ConfigDict(frozen=True)

    max_concurrency: int = Field(gt=0)
    """태스크 하나가 동시에 처리하는 회의 수입니다. 커넥션 수가 아닙니다."""

    gate: BatchGatePolicy
    """배치 게이트입니다."""

    poll_interval_seconds: float = Field(gt=0)

    delivery_limit: int = Field(gt=0)
    """한 배치를 바로 다시 처리하는 횟수의 상한입니다. 넘으면 `FAILED` 로 대기 칸에 옮기고 워터마크를 전진시킵니다."""

    close_after_deliveries: int = Field(gt=0)
    """한 구간을 몇 번째 배달까지 처리하고, 그래도 실패하면 처리 불가로 닫을지 정합니다. 대기 칸의 재처리도 셉니다."""

    reprocess_backoff_seconds: float = Field(gt=0)
    reprocess_backoff_max_seconds: float = Field(gt=0)
    """`FAILED` 구간을 다시 처리하기까지 기다리는 시간(초)입니다. 재처리 회차마다 두 배로 늘다가 상한에서 멈춥니다."""

    model_timeout_seconds: float = Field(gt=0)
    """분류 호출 하나의 시간 상한(초)입니다. 마감은 호출에만 걸고 쓰기는 끝까지 합니다."""

    attempt_stale_seconds: float = Field(gt=0)
    """열린 시도가 이보다 오래되면 연 태스크가 죽은 것으로 보고 회수합니다. 한 cycle 의 호출 마감을 다 덮어야 합니다."""

    idle_lane_stop_seconds: float = Field(gt=0)
    """서버가 끝을 알리지 않은 채 전사가 이만큼 멈춘 회의는 lane 을 `STOPPED_IDLE` 로 내립니다. 새 전사나 끝이 오면 되살아납니다."""

    judge_timeout_seconds: float = Field(gt=0)
    """판정(Jev) 호출 하나의 시간 상한(초)입니다. 넘으면 전부 통과·관계 없음으로 봅니다."""

    embedding_batch: int = Field(gt=0)
    """색인 작업이 한 회의에 한 주기 동안 채우는 임베딩 수입니다."""

    embedding_timeout_seconds: float = Field(gt=0)
    """한 회의의 임베딩 채우기에 주는 시간 상한(초)입니다. 넘으면 다음 주기가 이어 채웁니다."""

    index_interval_seconds: float = Field(gt=0)
    """색인 작업의 주기(초)입니다."""

    index_notes_per_tick: int = Field(gt=0)
    """색인 작업이 한 주기에 보는 회의 수입니다. 남은 회의는 다음 주기가 봅니다."""

    judge_enabled: bool
    """새 명제를 판정 port 로 거를지 정합니다."""

    unit_record_seconds: float = Field(gt=0)
    """표준 단위 기록에 주는 시간 상한(초)입니다. 넘으면 기록만 실패로 접고 apply 결과는 그대로 둡니다."""


class IndexingPolicy(BaseModel):
    """전사와 후보를 색인하고 되읽는 값입니다."""

    model_config = ConfigDict(frozen=True)

    max_chunk_size: int = Field(gt=0)
    """색인 조각의 토큰 상한입니다."""

    timeout_seconds: float = Field(gt=0)
    """색인을 기다리는 시간 상한(초)입니다. 넘으면 그 노트만 검색에서 빠집니다."""

    revival_batches: int = Field(gt=0)
    """되살리기 축에서 볼 과거 배치 수입니다."""


class ServerReadRetryPolicy(RetryPolicy):
    """AI가 App Server 자료를 읽을 때의 제한 재시도 예산입니다."""


class TurnHeartbeatPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    ttl_seconds: float = Field(default=45, gt=0)
    renew_seconds: float = Field(default=15, gt=0)
    accept_seconds: float = Field(default=3, gt=0, lt=5)
    cleanup_seconds: float = Field(default=0.5, gt=0)

    @model_validator(mode="after")
    def _survives_delayed_renewals(self) -> "TurnHeartbeatPolicy":
        if self.renew_seconds * 3 > self.ttl_seconds:
            raise ValueError("renew_seconds × 3 은 ttl_seconds 이하여야 합니다")
        if self.accept_seconds + self.cleanup_seconds >= 5:
            raise ValueError("생존 기록과 정리 예산 합은 서버 수락 상한보다 짧아야 합니다")
        return self


class TurnLockPolicy(BaseModel):
    """채팅 하나에서 턴 하나만 돌게 하는 Valkey 잠금의 값입니다."""

    model_config = ConfigDict(frozen=True)

    hold_seconds: float = Field(gt=0)
    """잠금 한 번의 기한(초)입니다. 살아 있는 실행이 갱신합니다."""

    wait_seconds: float = Field(gt=0)
    """같은 채팅의 앞 턴을 기다리는 상한(초)입니다. 넘으면 이 턴이 실패합니다."""

    poll_initial_seconds: float = Field(gt=0)
    poll_max_seconds: float = Field(gt=0)
    """기다리는 동안 다시 잡아 보는 간격(초)입니다. 처음 값에서 두 배씩 늘다가 최대 값에서 멈춥니다."""

    turn_timeout_seconds: float = Field(gt=0)
    """턴 하나(기다림 포함)의 시간 상한(초)입니다."""
    renew_seconds: float = Field(default=15, gt=0)
    heartbeat: TurnHeartbeatPolicy = TurnHeartbeatPolicy()

    @model_validator(mode="after")
    def _survives_delayed_renewals(self) -> "TurnLockPolicy":
        if self.renew_seconds * 3 > self.hold_seconds:
            raise ValueError("renew_seconds × 3 은 hold_seconds 이하여야 합니다")
        return self


class ToolsPolicy(BaseModel):
    """외부 provider(Linear·GitHub)를 부를 때의 상한입니다."""

    model_config = ConfigDict(frozen=True)

    http_timeout_seconds: float = Field(gt=0)
    """외부 호출 한 번의 시간 상한(초)입니다. 넘으면 그 도구만 실패로 접고 턴은 이어집니다."""
    write_intent_ttl_seconds: int = Field(gt=0)
    """같은 승인으로 바깥 쓰기를 다시 보내지 않도록 표시를 들고 있는 시간(초)입니다."""

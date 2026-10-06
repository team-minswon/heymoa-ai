"""배포가 아니라 실측이 정하는 운영 값입니다. 환경마다 다르지 않아서 정책에 있습니다."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "WRITE_PROTECT_SECONDS",
    "AnalysisQueuePolicy",
    "BatchGatePolicy",
    "ChatAdmissionPolicy",
    "ChatDrainPolicy",
    "IndexingPolicy",
    "LeaseRenewalPolicy",
    "LiveLanePolicy",
    "PromptFetchPolicy",
    "ServerReadRetryPolicy",
    "ToolsPolicy",
    "TurnLockPolicy",
    "TurnHeartbeatPolicy",
]

WRITE_PROTECT_SECONDS = 8.0
"""취소가 와도 승인된 외부 쓰기가 끝나기를 기다리는 상한입니다.

`ChatDrainPolicy` 의 `seconds + settle_seconds + 닫기 여유` 와 ECS `stopTimeout` 의 차이(10초)
안에서 정했고, 합이 stopTimeout 안인지 `test_manifest` 가 지킵니다. 정책이 아닌 이유는 이 값이
배포 설정(`deploy/ecs/task-definition.json`)과 같이 움직여야 해서입니다.
"""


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


class LeaseRenewalPolicy(BaseModel):
    """실행 임대를 짧게 쥐고 실행하는 프로세스가 주기마다 DB 시계로 늘립니다(APP-873, ADR 2026-10-05).

    일꾼이 죽으면 마지막 갱신 뒤 `ttl_seconds` 에 임대가 끝나, 다른 일꾼이 SQS 메시지의 첫 재가시에
    인수합니다. 값은 실측(DB 단절 길이 · 루프 정지)으로 조입니다.
    """

    model_config = ConfigDict(frozen=True)

    ttl_seconds: float = Field(gt=0)
    """갱신 한 번이 쥐는 길이입니다."""

    every_seconds: float = Field(gt=0)
    """갱신 주기입니다. 갱신 두 번을 놓쳐도 임대가 살아야 루프 정지 · DB 지연 한 번에 선점되지 않습니다."""

    @property
    def unconfirmed_after_seconds(self) -> float:
        """마지막 성공 뒤 이만큼 지나도록 못 늘렸으면 다음 주기에 임대가 끝나므로 확인할 길이 없어 멈춥니다.

        횟수가 아니라 경과 시간입니다 — 쓰기가 매번 늦게 실패하면 횟수로는 만료 뒤에도 돕니다.
        """
        return self.ttl_seconds - self.every_seconds

    @model_validator(mode="after")
    def _survives_two_missed_renewals(self) -> "LeaseRenewalPolicy":
        if self.every_seconds * 3 > self.ttl_seconds:
            raise ValueError("every_seconds × 3 은 ttl_seconds 이하여야 합니다")
        return self


class AnalysisQueuePolicy(BaseModel):
    """분석 큐(SQS) 호출의 값입니다(APP-872). 가시성·연장 주기는 큐 속성과 짝이라 자리만 여기이고,
    시한·재시도·알림 횟수는 실측으로 조이는 값입니다.

    연장 호출이 매달리면 다음 연장이 없어 가시성이 지나고 처리 중인 메시지가 다시 보입니다. 중복
    수신은 실행 임대가 막지만 수신 횟수가 늘어 DLQ 에 가까워집니다.
    """

    model_config = ConfigDict(frozen=True)

    visibility_seconds: int = Field(gt=0)
    """큐의 기본 가시성과 같은 값으로 연장합니다. 태스크가 죽으면 늦어도 이만큼 뒤에 다른 태스크가 받습니다."""

    extend_every_seconds: float = Field(gt=0)
    """처리하는 동안 이 주기로 가시성을 다시 늘립니다."""

    connect_timeout_seconds: float = Field(gt=0)
    read_timeout_seconds: float = Field(gt=0)
    """SQS 클라이언트의 시도 하나당 연결·읽기 시한입니다. 수신 long poll 보다 읽기 시한이 길어야 합니다."""

    max_attempts: int = Field(gt=0)
    """SQS 클라이언트의 호출당 시도 횟수 상한입니다(첫 시도 포함)."""

    call_timeout_seconds: float = Field(gt=0)
    """연장 호출 한 번(재시도 포함)의 상한입니다. 연장 주기보다 짧아야 다음 연장이 제때 섭니다."""

    extend_failures_before_alert: int = Field(gt=0)
    """연장이 이만큼 연속 실패하면 ERROR 한 번입니다. 주기 × 이 값이 가시성보다 짧아야 재가시 전에 알립니다."""

    lease_renewal: LeaseRenewalPolicy
    """실행 임대 갱신입니다. 갱신 루프는 연장 루프와 독립이라 마지막 갱신이 마지막 연장보다 최대 한 주기
    앞설 수 있어, TTL 이 가시성 − 연장 주기보다 짧아야 첫 재가시에 인수됩니다."""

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
        """N 번째 실패는 N 번째 주기에 호출 상한만큼 매달린 뒤 확정됩니다. 그때가 재가시보다 앞서야 합니다."""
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

    idle_lane_stop_seconds: float = Field(gt=0)
    """서버가 끝을 알리지 않은 채 전사가 이만큼 멈춘 회의는 lane 을 `STOPPED_IDLE` 로 내립니다. 내리지 않으면
    1 초 폴링의 밀린 회의와 목록 요청에 영영 남습니다. 목록이 새 전사나 끝을 실으면 되살아납니다."""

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

    relation_backoff_seconds: float = Field(gt=0)
    relation_backoff_max_seconds: float = Field(gt=0)
    """실패한 회의가 물러나는 시간입니다. `relation_backoff_seconds` 부터 실패마다 두 배로 이 상한까지 늘어
    원장 장애 동안 판정 호출과 원장 요청을 이 간격보다 자주 되풀이하지 않습니다."""

    relation_retry_window_seconds: float = Field(gt=0)
    """일시 장애로 실패하는 회의를 첫 실패부터 이만큼 다시 돌리고, 그 뒤에는 남은 도착을 버립니다.
    원장 장애가 이보다 길면 그 사이 회의의 관계가 빠집니다. 끝나지 않는 장애의 안전판이라 길게 둡니다.
    일시 장애가 아닌 오류는 `delivery_limit` 번만 다시 돌립니다."""

    relation_lease_seconds: float = Field(gt=0)
    """관계 흐름이 회의를 쥐는 담당 길이입니다. 흐름은 끝나면 놓으므로 이 값은 태스크가 죽었을 때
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
    """채팅 하나에서 턴 하나만 돌게 하는 잠금입니다. 잠금은 Valkey 키 하나이고 DB 연결을 쓰지 않습니다."""

    model_config = ConfigDict(frozen=True)

    hold_seconds: float = Field(gt=0)
    """잠금 한 번의 기한입니다. 살아 있는 실행이 갱신합니다. 기본값 축소는 모든 AI 태스크가
    갱신·쓰기 차단을 지원하는 것을 확인한 뒤에만 합니다."""

    wait_seconds: float = Field(gt=0)
    """같은 채팅의 앞 턴을 기다리는 상한입니다. 넘으면 이 턴이 실패합니다. server 가 조용한 턴을
    거두는 시간보다 짧아야 사용자에게 실패가 보입니다."""

    poll_initial_seconds: float = Field(gt=0)
    poll_max_seconds: float = Field(gt=0)
    """기다리는 동안 다시 잡아 보는 간격입니다. 처음 값에서 두 배씩 늘려 최대 값에서 멈춥니다."""

    turn_timeout_seconds: float = Field(gt=0)
    """턴 하나(기다림 포함)의 상한입니다. heartbeat·잠금 갱신은 이 상한을 늘리지 않습니다."""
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
    """한 번의 외부 호출 상한입니다. 넘으면 그 도구만 실패로 접히고 턴은 이어집니다."""

"""환경변수 설정.

**영역별로 나눕니다.** 각 모듈이 자기 것만 받으면, 무엇을 읽는지가 생성자 서명에
보이고 테스트가 그 영역만 세울 수 있습니다. 나눠도 환경변수 이름은 그대로입니다 —
영역이 각각 `BaseSettings`라 자기 이름으로 직접 읽습니다.

**yml과 나누는 기준**은 이렇습니다. 접속 주소·시크릿·환경마다 다른 값이 여기 오고,
역할 정의처럼 구조가 있고 환경과 무관한 것은 `profiles.yml`·`live.yml`에 있습니다.
"""

import os
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic.config import JsonDict
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from heymoa.infrastructure.config.aws_secrets import AwsSecretsSource

__all__ = [
    "DatabaseSettings",
    "LlmSettings",
    "ObservabilitySettings",
    "RuntimeSettings",
    "ServerSettings",
    "StreamSettings",
    "missing_in_prod",
]

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"

REQUIRED_IN_PROD: JsonDict = {"required_in_prod": True}
"""운영에 값이 꼭 있어야 하는 필드의 표식입니다. 배포 사전 검사(`scripts.check_settings`)가 이것만 봅니다."""

LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"})


class EnvSettings(BaseSettings):
    """영역별 설정이 공유하는 읽기 규칙입니다. 환경변수가 `.env`를 이깁니다."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """`prod`에서만 Secrets Manager를 끼웁니다.

        `app_env` 필드가 아니라 `os.environ`을 직접 보는 이유는, 소스를 정하는 이
        시점에는 아직 어떤 소스도 평가되지 않아서 필드 값을 알 수 없기 때문입니다.

        시크릿을 환경변수보다 **아래**에 둡니다. 잘못된 값이 시크릿에 들어갔을 때
        재배포 없이 환경변수로 덮을 자리를 남겨둬야 합니다.
        """
        if os.environ.get("APP_ENV") != "prod":
            return (init_settings, env_settings, dotenv_settings, file_secret_settings)
        return (
            init_settings,
            env_settings,
            AwsSecretsSource(settings_cls),
            dotenv_settings,
            file_secret_settings,
        )


class DatabaseSettings(EnvSettings):
    """접속·대기·TCP 설정입니다. 풀 크기와 lane 별 몫은 정책(`DatabasePolicy`)이 갖습니다."""

    url: str = Field(
        default=DEFAULT_DATABASE_URL,
        alias="DATABASE_URL",
        json_schema_extra=REQUIRED_IN_PROD,
        description="psycopg3는 같은 URL로 동기·비동기를 처리해서 Alembic과 앱이 하나를 공유합니다.",
    )
    echo: bool = Field(default=False, alias="DB_ECHO")
    pool_timeout_seconds: float = Field(default=30, gt=0, alias="DB_POOL_TIMEOUT_SECONDS")
    checkpoint_pool_timeout_seconds: float = Field(
        default=10, gt=0, alias="DB_CHECKPOINT_POOL_TIMEOUT_SECONDS"
    )
    """checkpoint 연결을 기다리는 상한입니다. 쿼리 하나의 상한(정책)과 같은 크기라, 앞 쿼리가
    끊길 때까지 기다린 뒤에도 못 받으면 그 턴만 실패합니다."""
    checkpoint_keepalives: bool = Field(default=True, alias="DB_CHECKPOINT_KEEPALIVES")
    checkpoint_keepalives_idle_seconds: int = Field(
        default=30, ge=0, alias="DB_CHECKPOINT_KEEPALIVES_IDLE_SECONDS"
    )
    checkpoint_keepalives_interval_seconds: int = Field(
        default=10, ge=0, alias="DB_CHECKPOINT_KEEPALIVES_INTERVAL_SECONDS"
    )
    checkpoint_keepalives_count: int = Field(
        default=3, ge=0, alias="DB_CHECKPOINT_KEEPALIVES_COUNT"
    )
    checkpoint_tcp_user_timeout_ms: int = Field(
        default=10_000, ge=0, alias="DB_CHECKPOINT_TCP_USER_TIMEOUT_MS"
    )


class LlmSettings(EnvSettings):
    """게이트웨이 접속 정보뿐입니다. 모델 이름도 상한도 `policies/`가 정합니다."""

    api_key: SecretStr = Field(
        default=SecretStr(""), alias="LLM_API_KEY", json_schema_extra=REQUIRED_IN_PROD
    )

    base_url: str = Field(
        default="",
        alias="GATEWAY_BASE_URL",
        json_schema_extra=REQUIRED_IN_PROD,
        description="채팅·임베딩이 함께 나가는 주소입니다. 한 주소가 세 표면을 다 갖습니다.",
    )
    """**비면 조립이 기동을 막습니다** (`container/adapters.py`). 모델 이름이 게이트웨이
    slug 라 다른 주소로는 안 통합니다."""


class ServerSettings(EnvSettings):
    """heymoa-server와 주고받는 것입니다. 공유 시크릿 헤더를 씁니다."""

    base_url: str = Field(default="http://localhost:8080", alias="SERVER_BASE_URL")
    internal_token: SecretStr = Field(
        default=SecretStr(""), alias="INTERNAL_API_TOKEN", json_schema_extra=REQUIRED_IN_PROD
    )
    timeout_seconds: float = Field(default=10.0, gt=0, alias="SERVER_TIMEOUT_SECONDS")

    trusted_callback_origins: str = Field(
        default="",
        alias="TRUSTED_CALLBACK_ORIGINS",
        description="쉼표로 나눕니다. 여기 없는 출처의 callback에는 내부 토큰을 싣지 않습니다.",
    )

    @property
    def callback_origins(self) -> tuple[str, ...]:
        """비우면 `base_url`만 믿습니다. 기본값이 "아무나"가 되면 안 됩니다."""
        listed = tuple(
            part.strip() for part in self.trusted_callback_origins.split(",") if part.strip()
        )
        return listed or (self.base_url,)


class StreamSettings(EnvSettings):
    """턴 프레임을 쓰는 Valkey 입니다. server 와 같은 클러스터를 봅니다."""

    url: str = Field(
        default="redis://localhost:6379/0", alias="VALKEY_URL", json_schema_extra=REQUIRED_IN_PROD
    )
    """운영은 `rediss://` (ElastiCache TLS). 비밀번호는 URL 에 안 넣습니다 — 로그에 남습니다."""

    password: SecretStr = Field(
        default=SecretStr(""), alias="VALKEY_PASSWORD", json_schema_extra=REQUIRED_IN_PROD
    )
    ttl_seconds: int = Field(default=600, gt=0, alias="TURN_STREAM_TTL_SECONDS")
    """스트림의 수명입니다. 프레임을 쓸 때마다 다시 겁니다. server 의 취소 키와 같은 값입니다."""

    maxlen: int = Field(default=20_000, gt=0, alias="TURN_STREAM_MAXLEN")
    """`MAXLEN ~`. 상한이 아니라 안전밸브입니다."""

    socket_timeout_seconds: float = Field(default=5.0, gt=0, alias="VALKEY_SOCKET_TIMEOUT_SECONDS")
    """명령 하나의 응답 상한입니다. 넘으면 그 프레임 쓰기가 실패하고 턴이 거기서 끝납니다.
    상한이 없으면 응답 없는 소켓에서 턴이 끝나지도 못하고 매달립니다."""

    connect_timeout_seconds: float = Field(
        default=5.0, gt=0, alias="VALKEY_CONNECT_TIMEOUT_SECONDS"
    )
    health_check_seconds: int = Field(default=30, ge=0, alias="VALKEY_HEALTH_CHECK_SECONDS")
    """이만큼 쉰 연결은 쓰기 전에 살아 있는지 봅니다. 중간 장비가 조용히 버린 연결을 거릅니다."""


class RuntimeSettings(EnvSettings):
    """배포마다 켜고 끄는 스위치입니다.

    분석 동작의 기준은 `policies/heymoa.yml`이 갖습니다. 후보 피드 주기가 아직
    여기 있는 것은 APP-514가 들여온 값이라서이고, 옮기는 것은 그쪽 범위입니다.
    """

    external_writes_enabled: bool = Field(default=False, alias="EXTERNAL_WRITES_ENABLED")
    """랩과 로컬에서는 외부 서비스의 쓰기 도구를 기본으로 막습니다."""

    live_context_enabled: bool = Field(default=False, alias="LIVE_CONTEXT_ENABLED")
    """실시간 lane 을 켭니다.

    **계약이 어긋난 server 를 기동에서 막지는 못합니다.** 실행 중인 server 의 계약 판을
    물어볼 자리가 없어서입니다. 대신 두 겹이 있습니다 — 빌드 때 `test_server_contract.py`
    가 우리가 부르는 경로를 계약과 대조하고, 실행 중에는 `LiveContractError` 가 lane 을
    세웁니다.

    **멈추는 범위가 어긋난 자리에 따라 다릅니다.** 회의 하나의 응답이면 그 lane 만
    `BLOCKED_CONTRACT` 로 서고, 회의 목록 응답이면 그 tick 이 통째로 멈춰 모든 회의가
    한 주기를 건너뜁니다."""

    live_relations_enabled: bool = Field(default=True, alias="LIVE_RELATIONS_ENABLED")
    """실시간 lane 이 명제 사이 관계를 제안하는가입니다.

    켜면 도착 명제마다 판정 호출이 하나 늘고, 관계 사건이 `relation_ledger` 가 고른 원장에
    쌓입니다. 기본 원장은 heymoa-ai DB 라 server 관계 사건 API 를 기다리지 않습니다. 배치
    게이트는 바뀌지 않습니다. 켬이 기본이고 문제는 관계 흐름 안에서 고칩니다.
    관계 흐름 실패·명제 수 급변이 운영 지표에 보일 때만 끕니다.
    """

    relation_ledger: Literal["database", "server"] = Field(
        default="database", alias="RELATION_LEDGER"
    )
    """관계 이력을 어디에 쓰는가입니다. `database` 는 heymoa-ai DB 의 작업 원장이고, `server` 는
    heymoa-server 관계 사건 API 입니다. 근거는 `docs/decisions/2026-10-01-relation-ledger-in-ai-db.md`.
    """

    meeting_summary_relations_enabled: bool = Field(
        default=False, alias="MEETING_SUMMARY_RELATIONS_ENABLED"
    )
    """안건 해석이 같은 run 의 RELATIONS 결과 중 안건 안쪽 관계를 읽습니다.

    켜고 끈 요약 품질 차이가 없어 기본은 꺼짐입니다. 켜면 SUMMARY 가 RELATIONS 뒤에 돕니다.
    """

    policy_manifest_path: Path | None = Field(default=None, alias="POLICY_MANIFEST_PATH")
    """정책 manifest 를 다른 파일로 바꿉니다. 비면 이미지에 담긴 것으로 돕니다.

    **자리별 정책 파일은 이 manifest 옆에서 찾습니다.** 짝 검사가 짧은 문턱과 큰 동시
    실행 상한을 이 통로로 밀어 넣습니다 — 값을 이미지에 담아 두면 짝이 그것을 못 바꿉니다.
    """

    @field_validator("policy_manifest_path", mode="before")
    @classmethod
    def _optional_path(cls, value: object) -> object:
        """빈 값은 안 준 것으로 봅니다.

        **지우는 것보다 비워 두는 것이 흔합니다.** 그대로 받으면 `Path(".")` 이 되어
        기동이 "디렉터리입니다" 로 죽고, 무엇을 고쳐야 하는지가 안 보입니다.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    queue_consumer_enabled: bool = Field(default=False, alias="SQS_CONSUMER_ENABLED")
    """server 가 보내는 큐(`NOTE_DELETED` 등)를 소비합니다.

    **꺼 둔 것이 기본입니다.** 큐와 권한이 없는 배포에서 켜면 수신 실패만 쌓입니다. 켜기 전에
    큐가 먼저 있어야 합니다(APP-711 배포 순서). 로컬·lab 은 `AWS_ENDPOINT_URL_SQS` 로 가짜
    SQS 를 가리킵니다 — boto3 가 직접 읽습니다."""

    queue_name: str = Field(default="heymoa-ai", alias="SQS_QUEUE_NAME")
    """이름으로 `GetQueueUrl` 합니다. server 설정의 `aws.sqs.queues.ai` 와 같은 값입니다."""

    analysis_consumer_enabled: bool = Field(default=False, alias="ANALYSIS_CONSUMER_ENABLED")
    """회의 분석 요청을 큐에서 받습니다 (APP-751)."""

    analysis_queue_name: str = Field(default="heymoa-meeting-analysis", alias="ANALYSIS_QUEUE_NAME")
    """server 설정의 회의 분석 큐와 같은 값입니다."""

    project_consumer_enabled: bool = Field(default=False, alias="PROJECT_CONSUMER_ENABLED")
    """프로젝트 분석 요청을 큐에서 받습니다 (APP-786). 이것을 켠 ai 가 나가기 전에 server 가 먼저 나가야
    합니다 — ai 가 먼저 나가면 옛 server 의 HTTP 요청이 받을 곳이 없습니다."""

    project_queue_name: str = Field(default="heymoa-project-analysis", alias="PROJECT_QUEUE_NAME")
    """server 설정의 프로젝트 분석 큐(`aws.sqs.queues.project-analysis`)와 같은 값입니다."""

    analysis_workers: int = Field(default=2, gt=0, alias="ANALYSIS_WORKERS")
    """분석 큐 하나(회의·프로젝트 각각)를 동시에 처리하는 일꾼 수입니다. 분석 동시 수는 이 값이
    정합니다 — 연결 풀 몫으로 자르지 않습니다 (APP-845)."""

    analysis_intake_max_loop_lag_seconds: float = Field(
        default=0.5, gt=0, alias="ANALYSIS_INTAKE_MAX_LOOP_LAG_SECONDS"
    )
    """이벤트 루프 지연이 이보다 크면 분석 큐 일꾼이 새 메시지를 받지 않습니다(APP-855). 받은 분석은
    끝까지 처리합니다. 실시간 tick 이 1초라 그 절반을 넘는 막힘부터 받기를 멈춥니다."""


class ObservabilitySettings(EnvSettings):
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_dir: str | None = Field(
        default=None,
        alias="LOG_DIR",
        description="비면 파일 로깅을 안 합니다. OTLP가 유실됐을 때 읽는 포렌식 사본입니다.",
    )

    langfuse_public_key: SecretStr = Field(
        default=SecretStr(""), alias="LANGFUSE_PUBLIC_KEY", json_schema_extra=REQUIRED_IN_PROD
    )
    langfuse_secret_key: SecretStr = Field(
        default=SecretStr(""), alias="LANGFUSE_SECRET_KEY", json_schema_extra=REQUIRED_IN_PROD
    )
    langfuse_base_url: str = Field(default="https://cloud.langfuse.com", alias="LANGFUSE_BASE_URL")
    langfuse_environment: str = Field(default="development", alias="LANGFUSE_ENVIRONMENT")

    @field_validator("log_level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        """오타를 기동 때 잡습니다. 안 잡으면 로그가 통째로 안 나가고 아무도 모릅니다.

        공백은 털어냅니다. `.env`와 compose에 딸려 오는 것을 오타로 셀 이유가 없습니다.
        """
        upper = value.strip().upper()
        if upper not in LOG_LEVELS:
            raise ValueError(
                f"모르는 로그 수준입니다: {value}. {sorted(LOG_LEVELS)} 중 하나여야 합니다"
            )
        return upper

    @property
    def tracing_enabled(self) -> bool:
        """키가 둘 다 있어야 켭니다. 하나만 있으면 Langfuse가 조용히 버립니다."""
        return bool(
            self.langfuse_public_key.get_secret_value()
            and self.langfuse_secret_key.get_secret_value()
        )


def missing_in_prod(*areas: BaseSettings) -> list[str]:
    """표식 달린 필드 가운데 값이 없거나 빈 것의 환경변수 이름을 돌려줍니다.

    어느 소스도 주지 않은 것(`model_fields_set` 밖)과 빈 값으로 준 것을 함께 셉니다.
    환경변수 `X=` 는 준 것으로 잡히지만 값이 비어 있습니다.
    """
    missing = []
    for area in areas:
        for name, field in type(area).model_fields.items():
            if field.json_schema_extra != REQUIRED_IN_PROD:
                continue
            value = getattr(area, name)
            text = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
            if name not in area.model_fields_set or not text.strip():
                missing.append(field.alias or name)
    return missing

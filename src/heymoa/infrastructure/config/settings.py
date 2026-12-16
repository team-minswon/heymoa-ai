"""환경변수 설정을 영역별로 나눠 담습니다."""

import os
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic.config import JsonDict
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from heymoa.infrastructure.config.aws_secrets import AwsSecretsSource

__all__ = [
    "AwsSettings",
    "ChatSettings",
    "LANE_NAMES",
    "DatabaseSettings",
    "DeletionSettings",
    "LiveSettings",
    "LlmSettings",
    "MeetingAnalysisSettings",
    "ObservabilitySettings",
    "RuntimeSettings",
    "ServerSettings",
    "StreamSettings",
    "enabled_lanes",
    "lane_names",
    "missing_in_prod",
]

LANE_NAMES = ("chat", "meeting_analysis", "live", "deletion")
"""이 프로세스가 돌릴 수 있는 lane 이름입니다. `chat` 은 HTTP 표면 전부이고, 나머지는 백그라운드 워커입니다."""


def lane_names(value: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in value.split(",") if name.strip())


def enabled_lanes(
    *,
    runtime: "RuntimeSettings",
    meeting_analysis: "MeetingAnalysisSettings",
    live: "LiveSettings",
    deletion: "DeletionSettings",
) -> tuple[str, ...]:
    """이 프로세스가 돌리는 lane 이름을 이름순으로 돌려줍니다. `ENABLED_LANES` 가 있으면 그것을, 없으면 lane 스위치를 따릅니다."""
    chosen = lane_names(runtime.enabled_lanes)
    if chosen:
        return tuple(sorted(set(chosen)))
    switches = {
        "chat": True,
        "meeting_analysis": meeting_analysis.enabled,
        "live": live.enabled,
        "deletion": deletion.enabled,
    }
    return tuple(sorted(name for name, enabled in switches.items() if enabled))


DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"

REQUIRED_IN_PROD: JsonDict = {"required_in_prod": True}
"""운영에서 값이 꼭 있어야 하는 필드의 표식입니다. 배포 사전 검사(`scripts.check_settings`)가 이 표식을 봅니다."""

LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"})


class EnvSettings(BaseSettings):
    """영역별 설정이 함께 쓰는 읽기 규칙입니다. 환경변수가 `.env` 보다 앞섭니다."""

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
        """`prod` 에서만 Secrets Manager 를 환경변수 뒤 순위의 소스로 넣습니다."""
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
    """Postgres 접속 주소입니다."""

    url: str = Field(
        default=DEFAULT_DATABASE_URL,
        alias="DATABASE_URL",
        json_schema_extra=REQUIRED_IN_PROD,
        description="psycopg3는 같은 URL로 동기·비동기를 처리해서 Alembic과 앱이 하나를 공유합니다.",
    )
    echo: bool = Field(default=False, alias="DB_ECHO")


class LlmSettings(EnvSettings):
    """모델 게이트웨이 접속 정보입니다."""

    api_key: SecretStr = Field(
        default=SecretStr(""), alias="LLM_API_KEY", json_schema_extra=REQUIRED_IN_PROD
    )

    base_url: str = Field(
        default="",
        alias="GATEWAY_BASE_URL",
        json_schema_extra=REQUIRED_IN_PROD,
        description="채팅·임베딩이 함께 나가는 주소입니다. 한 주소가 세 표면을 다 갖습니다.",
    )
    """모델 게이트웨이 주소입니다. 비어 있으면 조립이 기동을 막습니다."""


class ServerSettings(EnvSettings):
    """heymoa-server 주소와 공유 시크릿 헤더 설정입니다."""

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
        """내부 토큰을 실어도 되는 callback 출처입니다.

        Returns:
            목록이 비어 있으면 `base_url` 하나입니다.
        """
        listed = tuple(
            part.strip() for part in self.trusted_callback_origins.split(",") if part.strip()
        )
        return listed or (self.base_url,)


class StreamSettings(EnvSettings):
    """턴 프레임을 쓰는 Valkey 접속 설정입니다."""

    url: str = Field(
        default="redis://localhost:6379/0", alias="VALKEY_URL", json_schema_extra=REQUIRED_IN_PROD
    )
    """Valkey 주소입니다. 비밀번호는 URL 에 넣지 않습니다."""

    password: SecretStr = Field(
        default=SecretStr(""), alias="VALKEY_PASSWORD", json_schema_extra=REQUIRED_IN_PROD
    )
    ttl_seconds: int = Field(default=600, gt=0, alias="TURN_STREAM_TTL_SECONDS")
    """스트림 수명입니다. 프레임을 쓸 때마다 다시 겁니다."""

    maxlen: int = Field(default=20_000, gt=0, alias="TURN_STREAM_MAXLEN")
    """스트림 길이의 근사 상한(`MAXLEN ~`)입니다."""

    socket_timeout_seconds: float = Field(default=5.0, gt=0, alias="VALKEY_SOCKET_TIMEOUT_SECONDS")
    """명령 하나의 응답 상한입니다. 넘으면 그 프레임 쓰기가 실패하고 턴이 끝납니다."""

    connect_timeout_seconds: float = Field(
        default=5.0, gt=0, alias="VALKEY_CONNECT_TIMEOUT_SECONDS"
    )
    health_check_seconds: int = Field(default=30, ge=0, alias="VALKEY_HEALTH_CHECK_SECONDS")
    """이만큼 쉰 연결은 쓰기 전에 살아 있는지 확인합니다."""

    cancel_sweep_seconds: float = Field(default=3.0, gt=0, alias="TURN_CANCEL_SWEEP_SECONDS")
    """도는 턴들의 취소 키를 한꺼번에 확인하는 간격입니다."""


class RuntimeSettings(EnvSettings):
    """프로세스 전체에 걸리는 스위치입니다."""

    internal_auth_enforced: bool = Field(default=False, alias="INTERNAL_AUTH_ENFORCED")
    """켜면 내부 경로(채팅 · 승인 · 프롬프트)에서 `X-Internal-Token` 을 요구합니다. 검색 경로는 이 값과 상관없이 늘 요구합니다."""

    enabled_lanes: str = Field(default="", alias="ENABLED_LANES")
    """이 프로세스가 돌릴 lane 목록입니다(예: `chat`, `meeting_analysis,live,deletion`). 비어 있으면 lane 마다의 켜기 스위치를 따릅니다."""

    @field_validator("enabled_lanes")
    @classmethod
    def _known_lanes(cls, value: str) -> str:
        """모르는 lane 이름을 거릅니다.

        Raises:
            ValueError: `LANE_NAMES` 에 없는 이름이 있습니다.
        """
        unknown = set(lane_names(value)) - set(LANE_NAMES)
        if unknown:
            raise ValueError(f"모르는 lane 입니다: {sorted(unknown)}. 쓸 수 있는 것: {LANE_NAMES}")
        return value

    lab_routes_enabled: bool = Field(default=False, alias="LAB_ROUTES_ENABLED")
    """lab 만 쓰는 내부 쓰기 경로(프롬프트 후보 등록)를 엽니다."""

    policy_manifest_path: Path | None = Field(default=None, alias="POLICY_MANIFEST_PATH")
    """정책 manifest 파일 경로입니다. 비어 있으면 이미지에 담긴 것을 씁니다. 자리별 정책 파일은 이 manifest 옆에서 찾습니다."""

    @field_validator("policy_manifest_path", mode="before")
    @classmethod
    def _optional_path(cls, value: object) -> object:
        """빈 문자열을 None 으로 바꿉니다."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ObservabilitySettings(EnvSettings):
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_dir: str | None = Field(
        default=None,
        alias="LOG_DIR",
        description="비면 파일 로깅을 안 합니다. OTLP가 유실됐을 때 읽는 포렌식 사본입니다.",
    )

    @field_validator("log_level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        """로그 수준의 앞뒤 공백을 털고 대문자로 바꿉니다.

        Raises:
            ValueError: `LOG_LEVELS` 에 없는 수준입니다.
        """
        upper = value.strip().upper()
        if upper not in LOG_LEVELS:
            raise ValueError(
                f"모르는 로그 수준입니다: {value}. {sorted(LOG_LEVELS)} 중 하나여야 합니다"
            )
        return upper


def missing_in_prod(*areas: BaseSettings) -> list[str]:
    """운영 필수 표식이 달린 필드 가운데 값이 없거나 빈 것의 환경변수 이름을 돌려줍니다."""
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


class ChatSettings(EnvSettings):
    external_writes_enabled: bool = Field(default=False, alias="EXTERNAL_WRITES_ENABLED")
    """외부 서비스의 쓰기 도구를 켭니다. 랩과 로컬에서는 기본으로 꺼 둡니다."""


class LiveSettings(EnvSettings):
    enabled: bool = Field(default=False, alias="LIVE_CONTEXT_ENABLED")
    """실시간 lane 을 켭니다."""

    relations_enabled: bool = Field(default=True, alias="LIVE_RELATIONS_ENABLED")
    """실시간 lane 이 명제 사이 관계를 제안할지 정합니다."""


class MeetingAnalysisSettings(EnvSettings):
    enabled: bool = Field(default=False, alias="ANALYSIS_CONSUMER_ENABLED")
    """회의 분석 요청을 큐에서 받을지 정합니다."""

    queue_name: str = Field(default="heymoa-meeting-analysis", alias="ANALYSIS_QUEUE_NAME")
    """회의 분석 큐 이름입니다. server 설정과 같은 값입니다."""

    workers: int = Field(default=2, gt=0, alias="ANALYSIS_WORKERS")
    """분석 큐 하나(회의 · 프로젝트 각각)를 동시에 처리하는 일꾼 수입니다."""

    intake_max_loop_lag_seconds: float = Field(
        default=0.5, gt=0, alias="ANALYSIS_INTAKE_MAX_LOOP_LAG_SECONDS"
    )
    """이벤트 루프 지연이 이보다 크면 분석 큐 일꾼이 새 메시지를 받지 않습니다. 이미 받은 분석은 끝까지 처리합니다."""


class DeletionSettings(EnvSettings):
    enabled: bool = Field(default=False, alias="SQS_CONSUMER_ENABLED")
    """server 가 보내는 큐(`NOTE_DELETED` 등)를 소비할지 정합니다. 로컬 · lab 은 `AWS_ENDPOINT_URL_SQS` 로 가짜 SQS 를 가리킵니다."""

    queue_name: str = Field(default="heymoa-ai", alias="SQS_QUEUE_NAME")
    """`GetQueueUrl` 로 찾을 큐 이름입니다. server 설정의 `aws.sqs.queues.ai` 와 같은 값입니다."""


class AwsSettings(EnvSettings):
    region: str | None = Field(default=None, alias="AWS_REGION")
    """SQS 클라이언트의 region 입니다. 비어 있으면 boto3 기본값을 씁니다."""

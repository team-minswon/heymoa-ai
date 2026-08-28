"""환경변수 설정.

**영역별로 나눕니다.** 각 모듈이 자기 것만 받으면, 무엇을 읽는지가 생성자 서명에
보이고 테스트가 그 영역만 세울 수 있습니다. 나눠도 환경변수 이름은 그대로입니다 —
영역이 각각 `BaseSettings`라 자기 이름으로 직접 읽습니다.

**yml과 나누는 기준**은 이렇습니다. 접속 주소·시크릿·환경마다 다른 값이 여기 오고,
역할 정의처럼 구조가 있고 환경과 무관한 것은 `profiles.yml`·`sections.yml`에 있습니다.
"""

import os

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from heymoa.infrastructure.config.aws_secrets import AwsSecretsSource

__all__ = [
    "DatabaseSettings",
    "LlmSettings",
    "ObservabilitySettings",
    "RuntimeSettings",
    "ServerSettings",
]

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"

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
    url: str = Field(
        default=DEFAULT_DATABASE_URL,
        alias="DATABASE_URL",
        description="psycopg3는 같은 URL로 동기·비동기를 처리해서 Alembic과 앱이 하나를 공유합니다.",
    )
    echo: bool = Field(default=False, alias="DB_ECHO")


class LlmSettings(EnvSettings):
    """모델 이름은 `profiles.yml`이 정합니다. 여기 있는 것은 접속 정보뿐입니다."""

    api_key: SecretStr = Field(default=SecretStr(""), alias="LLM_API_KEY")
    api_base: str | None = Field(default=None, alias="LLM_BASE_URL")

    embedding_model: str = Field(default="text-embedding-3-small", alias="EMBEDDING_MODEL")
    embedding_api_base: str | None = Field(
        default=None,
        alias="EMBEDDING_BASE_URL",
        description="채팅 게이트웨이 주소를 넣지 마세요. 임베딩 엔드포인트가 없으면 404가 조용히 삼켜집니다.",
    )


class ServerSettings(EnvSettings):
    """heymoa-server와 주고받는 것입니다. 공유 시크릿 헤더를 씁니다."""

    base_url: str = Field(default="http://localhost:8080", alias="SERVER_BASE_URL")
    internal_token: SecretStr = Field(default=SecretStr(""), alias="INTERNAL_API_TOKEN")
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


class RuntimeSettings(EnvSettings):
    """한 요청이 어떻게 돌지입니다. 역할 정의가 아니라 운영 값이라 여기 있습니다."""

    approval_timeout_seconds: float = Field(
        default=300.0,
        gt=0,
        alias="APPROVAL_TIMEOUT_SECONDS",
        description="지나면 거절입니다. 오류가 아닙니다. 계약이 정한 값이라 혼자 못 바꿉니다.",
    )
    """계약(`interfaces/common-conventions.md` §8)이 300초로 고정했습니다.

    heymoa-server의 SSE 수명이 이 값을 근거로 잡혀 있습니다. 줄이면 우리가 먼저 거절하고,
    그 뒤 도착한 승인은 404인데 화면에는 카드가 그대로 떠 있습니다.
    """
    max_chunk_size: int = Field(
        default=500,
        gt=0,
        alias="MAX_CHUNK_SIZE",
        description="색인 조각의 토큰 상한입니다. 임베딩 모델이 바뀌면 같이 바뀝니다.",
    )
    live_context_enabled: bool = Field(default=False, alias="LIVE_CONTEXT_ENABLED")
    """실시간 lane 을 켭니다.

    **계약이 어긋난 server 를 기동에서 막지는 못합니다.** 실행 중인 server 의 계약 판을
    물어볼 자리가 없어서입니다. 대신 두 겹이 있습니다 — 빌드 때 `test_server_contract.py`
    가 우리가 부르는 경로를 계약과 대조하고, 실행 중에는 `LiveContractError` 가 lane 을
    세웁니다.

    **멈추는 범위가 어긋난 자리에 따라 다릅니다.** 회의 하나의 응답이면 그 lane 만
    `BLOCKED_CONTRACT` 로 서고, 회의 목록 응답이면 그 tick 이 통째로 멈춰 모든 회의가
    한 주기를 건너뜁니다."""
    live_context_token_threshold: int = Field(
        default=150, gt=0, alias="LIVE_CONTEXT_TOKEN_THRESHOLD"
    )
    live_context_time_threshold_seconds: float = Field(
        default=15.0, gt=0, alias="LIVE_CONTEXT_TIME_THRESHOLD_SECONDS"
    )
    live_context_poll_interval_seconds: float = Field(
        default=1.0, gt=0, alias="LIVE_CONTEXT_POLL_INTERVAL_SECONDS"
    )
    live_context_max_concurrency: int = Field(default=4, gt=0, alias="LIVE_CONTEXT_MAX_CONCURRENCY")
    """한 tick 이 동시에 끄는 회의 수입니다.

    **연결 풀이 지배 변수입니다.** 회의 하나가 advisory lock 연결을 cycle 내내 쥐고,
    그 안에서 원장 쓰기가 연결을 하나 더 씁니다. 상한이 없으면 회의가 풀(기본 15)을
    다 먹고, 그 다음 원장 쓰기가 연결을 기다리는데 그 쓰기가 끝나야 lock 이 풀려서
    전부 timeout 됩니다. 같은 engine 을 쓰는 채팅·분석까지 같이 굶습니다.

    **이 값은 조립에서 한 번 더 잘립니다** (`lanes.SAFE_LIVE_CONCURRENCY`). 풀보다 큰
    값을 줘도 상한이 무의미해지지 않게 하려는 것입니다."""


class ObservabilitySettings(EnvSettings):
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_dir: str | None = Field(
        default=None,
        alias="LOG_DIR",
        description="비면 파일 로깅을 안 합니다. OTLP가 유실됐을 때 읽는 포렌식 사본입니다.",
    )

    langfuse_public_key: SecretStr = Field(default=SecretStr(""), alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: SecretStr = Field(default=SecretStr(""), alias="LANGFUSE_SECRET_KEY")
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

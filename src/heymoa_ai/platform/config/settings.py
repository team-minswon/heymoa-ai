"""환경변수 설정.

영역별로 나눠서 각 모듈이 자기 것만 받게 합니다. 나눠도 환경변수 이름은 그대로입니다 —
영역이 각각 `BaseSettings`라 자기 이름으로 직접 읽습니다.
"""

import os
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from heymoa_ai.platform.config.aws_secrets import AwsSecretsSource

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

        `app_env` 필드가 아니라 `os.environ`을 직접 보는 이유는, 소스를 정하는 이 시점에는
        아직 어떤 소스도 평가되지 않아서 필드 값을 알 수 없기 때문입니다.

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
    echo: bool = Field(default=False, alias="DB_ECHO", description="SQL을 로그로 흘립니다.")


class LlmSettings(EnvSettings):
    provider: Literal["openai", "vllm", "bedrock"] = Field(default="openai", alias="LLM_PROVIDER")
    model: str = Field(default="gpt-5", alias="LLM_MODEL")
    base_url: str | None = Field(
        default=None,
        alias="LLM_BASE_URL",
        description="vLLM일 때만 씁니다. OpenAI 호환이라 주소만 바꾸면 됩니다.",
    )
    api_key: SecretStr = Field(
        default=SecretStr(""),
        alias="OPENAI_API_KEY",
        description="`SecretStr`이라 설정을 찍어도 값이 안 샙니다. 쓸 땐 `.get_secret_value()`.",
    )
    embedding_model: str = Field(
        default="text-embedding-3-small",
        alias="EMBEDDING_MODEL",
        description="차원은 설정으로 안 뺍니다 — 바꾸면 마이그레이션도 같이 바뀝니다.",
    )
    reasoning_effort: str | None = Field(
        default=None,
        alias="LLM_REASONING_EFFORT",
        description="분석용 추론 강도. 비우면 provider 기본값을 씁니다 (`.env.example`에 측정치).",
    )
    chat_reasoning_effort: str | None = Field(
        default="low",
        alias="LLM_CHAT_REASONING_EFFORT",
        description="채팅용 추론 강도. 사람이 첫 토큰을 기다려서 분석과 갈라 둡니다 (APP-236).",
    )

    @property
    def chat_effort(self) -> str | None:
        """채팅 강도를 비우면 분석 값을 따릅니다. 둘을 따로 두되 하나만 정할 수 있게 합니다."""
        return self.chat_reasoning_effort or self.reasoning_effort


class ObservabilitySettings(EnvSettings):
    log_level: str = Field(
        default="INFO",
        alias="LOG_LEVEL",
        description="루트 로거 레벨. 소문자로 줘도 받습니다.",
    )
    log_dir: str | None = Field(
        default=None,
        alias="LOG_DIR",
        description="비면 파일 로깅을 안 합니다. OTLP가 유실됐을 때 읽는 포렌식 사본입니다.",
    )
    langfuse_public_key: SecretStr = Field(
        default=SecretStr(""),
        alias="LANGFUSE_PUBLIC_KEY",
        description="비어 있으면 트레이싱을 안 붙입니다 — 키가 곧 스위치라 별도 플래그가 없습니다.",
    )
    langfuse_secret_key: SecretStr = Field(default=SecretStr(""), alias="LANGFUSE_SECRET_KEY")
    langfuse_base_url: str = Field(default="https://cloud.langfuse.com", alias="LANGFUSE_BASE_URL")
    langfuse_environment: str = Field(default="development", alias="LANGFUSE_ENVIRONMENT")

    @field_validator("log_level")
    @classmethod
    def _normalize_level(cls, value: str) -> str:
        """`LOG_LEVEL=debug`처럼 소문자로 줘도 받습니다.

        환경변수를 소문자로 쓰는 관행이 흔한데 그대로 넘기면 `setLevel`이 `Unknown level`로
        터져서 로그 수준을 바꾸려다 기동이 죽습니다.
        """
        level = value.strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError(f"로그 레벨이 아니다: {value!r}")
        return level

    @property
    def tracing_enabled(self) -> bool:
        return bool(self.langfuse_public_key.get_secret_value())


class ServerSettings(EnvSettings):
    base_url: str = Field(
        default="http://localhost:8080",
        alias="HEYMOA_SERVER_BASE_URL",
        description="heymoa-server 주소입니다. 내부망이라 스킴은 http로 둡니다.",
    )
    internal_token: SecretStr = Field(
        default=SecretStr(""),
        alias="INTERNAL_TOKEN",
        description="내부 조회 API의 공유 시크릿. 두 경로가 `X-Internal-Token`으로 요구합니다.",
    )
    callback_timeout_seconds: float = Field(default=10.0, alias="CALLBACK_TIMEOUT_SECONDS")

    @property
    def token(self) -> str:
        return self.internal_token.get_secret_value()


class RuntimeSettings(EnvSettings):
    analysis_workers: int = Field(
        default=2,
        ge=1,
        alias="ANALYSIS_WORKERS",
        description="동시 LLM 요청은 이 값 × 3입니다. 0이면 소비자가 없는데 API가 202를 계속 냅니다.",
    )
    approval_timeout_seconds: float = Field(
        default=300.0,
        alias="APPROVAL_TIMEOUT_SECONDS",
        description="쓰기 도구 승인 대기 상한. 만료는 거절이지 오류가 아닙니다(계약).",
    )


class Settings(EnvSettings):
    """영역 다섯을 담습니다. 이 객체를 통째로 받는 곳은 조립 지점뿐입니다."""

    app_env: Literal["local", "dev", "prod"] = Field(
        default="local",
        alias="APP_ENV",
        description="`prod`일 때만 Secrets Manager를 읽습니다. `dev`는 CI·통합테스트 자리입니다.",
    )
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LlmSettings = Field(default_factory=LlmSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)
    server: ServerSettings = Field(default_factory=ServerSettings)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)

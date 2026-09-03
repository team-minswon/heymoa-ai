from dataclasses import dataclass

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
    StreamSettings,
)

__all__ = ["Settings"]


@dataclass(frozen=True, slots=True)
class Settings:
    """영역별 설정을 한 덩어리로 나릅니다. 환경변수를 읽는 자리는 이 파일뿐입니다."""

    database: DatabaseSettings
    llm: LlmSettings
    server: ServerSettings
    runtime: RuntimeSettings
    observability: ObservabilitySettings
    stream: StreamSettings

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database=DatabaseSettings(),
            llm=LlmSettings(),
            server=ServerSettings(),
            runtime=RuntimeSettings(),
            observability=ObservabilitySettings(),
            stream=StreamSettings(),
        )

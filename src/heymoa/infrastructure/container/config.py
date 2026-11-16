from dataclasses import dataclass, field

from heymoa.infrastructure.config.settings import (
    AwsSettings,
    ChatSettings,
    DatabaseSettings,
    DeletionSettings,
    LiveSettings,
    LlmSettings,
    MeetingAnalysisSettings,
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
    chat: ChatSettings = field(default_factory=ChatSettings)
    live: LiveSettings = field(default_factory=LiveSettings)
    meeting_analysis: MeetingAnalysisSettings = field(default_factory=MeetingAnalysisSettings)
    deletion: DeletionSettings = field(default_factory=DeletionSettings)
    aws: AwsSettings = field(default_factory=AwsSettings)
    """lane 마다 하나입니다. lane 은 자기 설정만 읽습니다."""

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database=DatabaseSettings(),
            llm=LlmSettings(),
            server=ServerSettings(),
            runtime=RuntimeSettings(),
            observability=ObservabilitySettings(),
            stream=StreamSettings(),
            chat=ChatSettings(),
            live=LiveSettings(),
            meeting_analysis=MeetingAnalysisSettings(),
            deletion=DeletionSettings(),
            aws=AwsSettings(),
        )

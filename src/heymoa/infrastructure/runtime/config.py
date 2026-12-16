from dataclasses import dataclass, field

from heymoa.infrastructure.config.settings import (
    LANE_NAMES,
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
    enabled_lanes,
)

__all__ = ["Settings"]


@dataclass(frozen=True, slots=True)
class Settings:
    """영역별 설정을 한 덩어리로 나릅니다."""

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
    """lane 마다 하나씩 둡니다. lane 은 자기 설정만 읽습니다."""

    def enables(self, lane: str) -> bool:
        """이 프로세스가 그 lane 을 돌리는지 판정합니다.

        Raises:
            KeyError: 모르는 lane 이름일 때입니다.
        """
        if lane not in LANE_NAMES:
            raise KeyError(lane)
        return lane in self.enabled_lanes()

    def enabled_lanes(self) -> tuple[str, ...]:
        """이 프로세스가 돌리는 lane 이름을 이름순으로 돌려줍니다."""
        return enabled_lanes(
            runtime=self.runtime,
            meeting_analysis=self.meeting_analysis,
            live=self.live,
            deletion=self.deletion,
        )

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

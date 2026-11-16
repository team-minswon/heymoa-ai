"""lane 하나가 자기 서비스를 만들고 워커를 등록합니다. 실행기는 lane 목록을 돌기만 합니다."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.connections import Connections
from heymoa.infrastructure.container.shared import Shared
from heymoa.infrastructure.container.workers import WorkerSupervisor
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["Lane", "LaneParts"]


@dataclass(frozen=True, slots=True)
class LaneParts:
    """lane 이 만들 때 쓰는 재료입니다. 앞 단계들이 연 것입니다."""

    settings: Settings
    policy: Policies
    opened: Connections
    shared: Shared


class Lane(ABC):
    """꺼져 있으면 서비스도 워커도 만들지 않습니다. 켜졌는지는 `Settings.enables(name)` 가 정합니다."""

    name: ClassVar[str]

    def is_enabled(self, settings: Settings) -> bool:
        return settings.enables(self.name)

    @abstractmethod
    def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
        """서비스를 만들고 워커를 등록만 합니다. 띄우는 것은 워커 단계입니다."""

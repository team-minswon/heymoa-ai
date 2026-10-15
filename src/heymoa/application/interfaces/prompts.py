from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence

from heymoa.application.dto.prompts import PromptActivationDto, PromptOrigin, PromptVersionDto

__all__ = ["PinnedPromptMissingError", "PromptLookup", "PromptVersions"]


class PromptLookup(ABC):
    """모델 호출이 프롬프트를 찾는 자리입니다. 읽기만 합니다."""

    @abstractmethod
    async def load_active_versions(self) -> Mapping[str, PromptVersionDto]:
        """이름마다 마지막으로 활성화한 버전입니다. 활성화한 적 없는 이름은 없습니다."""

    @abstractmethod
    async def find_version(self, name: str, version: str) -> PromptVersionDto | None: ...


class PromptVersions(PromptLookup):
    """프롬프트 버전 저장소입니다. 버전 행은 바꾸지 않고, 활성화는 덧붙이기만 합니다."""

    @abstractmethod
    async def register_version(
        self, name: str, text: str, origin: PromptOrigin
    ) -> tuple[PromptVersionDto, bool]:
        """버전을 등록합니다.

        Returns:
            등록된 버전과 새로 만들었는지. 같은 이름에 같은 본문이 이미 있으면 기존 행(처음 출처 그대로)과
            False 입니다.
        """

    @abstractmethod
    async def activate_prompts(
        self, prompts: Mapping[str, str], deploy_commit: str
    ) -> Sequence[str]:
        """`{이름: 본문}` 을 yml 출처로 등록하고 활성화합니다. 전부 되거나 하나도 안 됩니다.

        본문이 같고 이미 활성인 이름은 버전도 이력도 늘지 않습니다.

        Returns:
            활성 버전이 바뀐 이름입니다.
        """

    @abstractmethod
    async def load_versions(self) -> Sequence[PromptVersionDto]:
        """모든 버전입니다. 이름, 등록 시각 순입니다."""

    @abstractmethod
    async def load_activations(self) -> Sequence[PromptActivationDto]:
        """모든 활성화 이력입니다. 이름, 활성화 순입니다."""


class PinnedPromptMissingError(LookupError):
    """실행이 지정한 프롬프트 버전이 없습니다. yml 로 대신 돌면 후보를 돌렸다고 믿는 결과가 운영 프롬프트로 나옵니다."""

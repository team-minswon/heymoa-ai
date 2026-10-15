"""프롬프트 버전을 등록·활성화·조회합니다. 운영 활성화는 배포 태스크만 부릅니다."""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.prompts import PromptCatalogDto, PromptOrigin, PromptVersionDto
from heymoa.application.interfaces.prompts import PromptVersions

__all__ = ["PromptVersionService"]


class PromptVersionService:
    def __init__(self, versions: PromptVersions) -> None:
        self._versions = versions

    async def register_candidate(self, name: str, text: str) -> tuple[PromptVersionDto, bool]:
        """lab 후보를 등록합니다. 활성 버전은 바꾸지 않습니다."""
        return await self._versions.register_version(name, text, PromptOrigin.LAB)

    async def activate_prompts(
        self, prompts: Mapping[str, str], deploy_commit: str
    ) -> Sequence[str]:
        """yml 의 이름을 모두 등록하고 활성화합니다.

        본문이 같은 이름은 버전도 이력도 늘지 않습니다. 그래서 같은 yml 로 다시 돌려도 아무것도 바뀌지
        않습니다. yml 에서 빠진 이름은 건드리지 않습니다.

        Returns:
            활성 버전이 바뀐 이름입니다.
        """
        changed: list[str] = []
        for name, text in sorted(prompts.items()):
            version, _ = await self._versions.register_version(name, text, PromptOrigin.YML)
            if await self._versions.activate_version(name, version.version, deploy_commit):
                changed.append(name)
        return changed

    async def load_catalog(self) -> PromptCatalogDto:
        return PromptCatalogDto(
            await self._versions.load_active_versions(),
            await self._versions.load_versions(),
            await self._versions.load_activations(),
        )

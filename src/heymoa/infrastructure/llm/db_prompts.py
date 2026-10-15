import asyncio
from collections.abc import Mapping

from heymoa.application.dto.prompts import PINNED_PROMPT_VERSIONS
from heymoa.application.interfaces.prompts import PinnedPromptMissingError, PromptVersions
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt
from heymoa.infrastructure.observability.prompts import PromptSourceKind, PromptSourceObserver

__all__ = ["DbPrompts"]


class DbPrompts(PromptSource):
    """ai DB 의 활성 버전을 읽습니다. 활성 버전이 없거나 DB 를 못 읽으면 yml 로 돕니다.

    활성 버전은 처음 성공한 조회를 프로세스가 끝날 때까지 씁니다. 운영 활성화는 서비스 교체 전에만
    일어나기 때문입니다. 실패와 빈 결과는 담아 두지 않아서, DB 가 돌아오면 다음 호출부터 DB 를 읽습니다.
    """

    def __init__(
        self,
        versions: PromptVersions,
        fallbacks: Mapping[str, str],
        observer: PromptSourceObserver,
    ) -> None:
        self._versions = versions
        self._fallbacks = fallbacks
        self._observer = observer
        self._active: Mapping[str, str] | None = None
        self._loading = asyncio.Lock()
        self._pinned: dict[tuple[str, str], str] = {}

    async def resolve(self, name: str) -> ResolvedPrompt:
        pinned = PINNED_PROMPT_VERSIONS.get().get(name)
        if pinned is not None:
            return ResolvedPrompt(await self._load_pinned(name, pinned), None)
        try:
            active = await self._load_active()
        except Exception as error:
            self._observer.report_yml_fallback(name, type(error).__name__)
            return ResolvedPrompt(self._fallbacks[name], None)
        if name not in active:
            self._observer.report_yml_fallback(name, "no_active_version")
            return ResolvedPrompt(self._fallbacks[name], None)
        self._observer.report_source(name, PromptSourceKind.DB)
        return ResolvedPrompt(active[name], None)

    async def _load_active(self) -> Mapping[str, str]:
        async with self._loading:
            if self._active is None:
                loaded = await self._versions.load_active_versions()
                if not loaded:
                    return {}
                self._active = {name: version.text for name, version in loaded.items()}
            return self._active

    async def _load_pinned(self, name: str, version: str) -> str:
        """지정 버전은 yml 로 대신하지 않습니다. 없거나 못 읽으면 그 실행이 실패합니다."""
        key = (name, version)
        if key not in self._pinned:
            found = await self._versions.find_version(name, version)
            if found is None:
                raise PinnedPromptMissingError(f"지정한 프롬프트 버전이 없습니다: {name} {version}")
            self._pinned[key] = found.text
        self._observer.report_source(name, PromptSourceKind.PINNED)
        return self._pinned[key]

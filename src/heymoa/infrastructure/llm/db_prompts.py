import asyncio
from collections.abc import Mapping

from heymoa.application.dto.prompts import PINNED_PROMPT_VERSIONS
from heymoa.application.interfaces.prompts import PinnedPromptMissingError, PromptLookup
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
        versions: PromptLookup,
        fallbacks: Mapping[str, str],
        observer: PromptSourceObserver,
        *,
        prefix: str = "",
    ) -> None:
        self._versions = versions
        self._fallbacks = fallbacks
        self._observer = observer
        self._prefix = prefix
        self._active: Mapping[str, str] | None = None
        self._loading: asyncio.Task[Mapping[str, str]] | None = None

    async def resolve(self, name: str) -> ResolvedPrompt:
        fallback_name = name
        name = self._prefix + name
        pinned = PINNED_PROMPT_VERSIONS.get().get(name)
        if pinned is not None:
            return ResolvedPrompt(name, await self._load_pinned(name, pinned))
        try:
            active = await self._load_active()
        except Exception as error:
            self._observer.report_yml_fallback(name, type(error).__name__)
            return ResolvedPrompt(name, self._fallbacks[fallback_name])
        if name not in active:
            self._observer.report_yml_fallback(name, "no_active_version")
            return ResolvedPrompt(name, self._fallbacks[fallback_name])
        self._observer.report_source(name, PromptSourceKind.DB)
        return ResolvedPrompt(name, active[name])

    async def _load_active(self) -> Mapping[str, str]:
        """동시에 들어온 호출은 진행 중인 조회 하나를 함께 기다립니다. 실패도 그 묶음이 같이 받습니다."""
        if self._active is not None:
            return self._active
        if self._loading is None:
            self._loading = asyncio.ensure_future(self._fetch_active())
            self._loading.add_done_callback(self._forget_loading)
        return await asyncio.shield(self._loading)

    async def _fetch_active(self) -> Mapping[str, str]:
        loaded = await self._versions.load_active_versions()
        if loaded:
            self._active = {name: version.text for name, version in loaded.items()}
        return self._active or {}

    def _forget_loading(self, task: asyncio.Task[Mapping[str, str]]) -> None:
        """성공·실패·취소 어느 쪽이든 지웁니다. 남으면 다음 호출이 끝난 조회를 계속 받습니다."""
        self._loading = None
        if not task.cancelled():
            task.exception()

    async def _load_pinned(self, name: str, version: str) -> str:
        """지정 버전은 yml 로 대신하지 않습니다. 없거나 못 읽으면 그 실행이 실패합니다.

        담아 두지 않습니다. lab 실행에서만 쓰여서 호출마다 읽어도 되고, 담으면 상한을 따로 둬야 합니다.
        """
        found = await self._versions.find_version(name, version)
        if found is None:
            raise PinnedPromptMissingError(f"지정한 프롬프트 버전이 없습니다: {name} {version}")
        self._observer.report_source(name, PromptSourceKind.PINNED)
        return found.text

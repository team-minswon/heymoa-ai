"""같은 조합의 모델 클라이언트는 한 번만 만듭니다."""

from collections.abc import Sequence

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm.gateway import client_factory

__all__ = ["ModelRegistry"]


class ModelRegistry:
    """요청이 같으면 같은 클라이언트 인스턴스를 돌려줍니다."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        timeout_seconds: float,
        providers: tuple[str, ...],
        callbacks: Sequence[BaseCallbackHandler] = (),
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Args:
        callbacks: 이 registry 가 만드는 모든 클라이언트에 붙는 콜백입니다.
        http_client: 이 registry 가 만드는 모든 클라이언트가 쓰는 httpx 클라이언트입니다.
        """
        self._api_key = api_key
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._providers = providers
        self._callbacks = list(callbacks)
        self._http = {} if http_client is None else {"http_async_client": http_client}
        self._models: dict[tuple[object, ...], BaseChatModel] = {}

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
        watch_progress: bool = False,
    ) -> BaseChatModel:
        """이 자리가 낼 요청을 먼저 정하고, 같은 요청의 클라이언트가 있으면 그것을 돌려줍니다."""
        options = client_factory.ClientOptions.of(
            spec,
            spec.providers or self._providers,
            max_retries=max_retries,
            output_token_limit=output_token_limit,
            watch_progress=watch_progress,
        )
        key = options.cache_key
        if key not in self._models:
            self._models[key] = client_factory.build(
                options,
                self._api_key,
                self._base_url,
                timeout_seconds=self._timeout_seconds,
                callbacks=self._callbacks,
                **self._http,
            )
        return self._models[key]

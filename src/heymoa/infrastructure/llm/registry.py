"""같은 조합은 한 번만 만듭니다.

어떻게 만드는지는 `models.py`에 있습니다. 여기는 몇 개 만드는지만 봅니다.
"""

from collections.abc import Sequence

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm import models

__all__ = ["ModelRegistry"]


class ModelRegistry:
    """요청이 같으면 같은 인스턴스입니다. 노드마다 새로 만들지 않습니다."""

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
        """`callbacks`·`http_client` 는 이 registry 가 만드는 모든 클라이언트에 붙습니다.

        운영 조립은 호출 기록기와 실비를 읽는 게이트웨이 클라이언트를 넘깁니다. 안 넘기면 LangChain 기본입니다.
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
        """이 자리가 낼 요청을 먼저 정하고, 같은 요청이 있으면 그것을 돌려줍니다.

        **세는 값과 만드는 값이 같은 하나여야 합니다.** 요청을 가르는 값이 하나라도
        빠지면 자리끼리 클라이언트를 잘못 물려받습니다 — 구조화 출력을 요구하는 자리가
        먼저 만들어지면 도구를 쓰는 자리가 `require_parameters` 를 달고 나가 매 턴 404 입니다.
        """
        options = models.ClientOptions.of(
            spec,
            spec.providers or self._providers,
            max_retries=max_retries,
            output_token_limit=output_token_limit,
            watch_progress=watch_progress,
        )
        key = options.cache_key
        if key not in self._models:
            self._models[key] = models.build(
                options,
                self._api_key,
                self._base_url,
                timeout_seconds=self._timeout_seconds,
                callbacks=self._callbacks,
                **self._http,
            )
        return self._models[key]

"""같은 조합은 한 번만 만듭니다.

어떻게 만드는지는 `models.py`에 있습니다. 여기는 몇 개 만드는지만 봅니다.
"""

from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm import models

__all__ = ["ModelRegistry"]


class ModelRegistry:
    """호출 인자가 같으면 같은 인스턴스입니다. 노드마다 새로 만들지 않습니다."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        timeout_seconds: float,
        providers: tuple[str, ...],
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._providers = providers
        self._models: dict[
            tuple[str, str, int | None, int | None, frozenset[str]], BaseChatModel
        ] = {}

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
    ) -> BaseChatModel:
        providers = spec.providers or self._providers
        # **자리별 목록이 키에 있어야 합니다.** 없으면 좁힌 자리와 안 좁힌 자리가 같은
        # 클라이언트를 나눠 써서, 좁힌 자리가 허용 밖 provider 로 나갑니다. 나가는 값은
        # 어휘로 모인 목록이라 키도 같은 어휘로 잡습니다 — 적은 모양이 달라도 같은
        # 목록이면 클라이언트가 하나입니다.
        key = (
            spec.model,
            spec.effort.value,
            max_retries,
            output_token_limit,
            models.provider_slugs(providers),
        )
        if key not in self._models:
            self._models[key] = models.build(
                spec,
                self._api_key,
                self._base_url,
                timeout_seconds=self._timeout_seconds,
                providers=providers,
                max_retries=max_retries,
                output_token_limit=output_token_limit,
            )
        return self._models[key]

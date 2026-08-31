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
        self._models: dict[tuple[str, str, int | None, int | None, bool], BaseChatModel] = {}

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
    ) -> BaseChatModel:
        # 요구 능력이 라우팅 제약을 정하므로 키에 같이 넣습니다 — 같은 모델이라도
        # 요구가 다르면 다른 클라이언트입니다.
        key = (
            spec.model,
            spec.effort.value,
            max_retries,
            output_token_limit,
            bool(spec.required_capabilities()),
        )
        if key not in self._models:
            self._models[key] = models.build(
                spec,
                self._api_key,
                self._base_url,
                timeout_seconds=self._timeout_seconds,
                providers=self._providers,
                max_retries=max_retries,
                output_token_limit=output_token_limit,
            )
        return self._models[key]

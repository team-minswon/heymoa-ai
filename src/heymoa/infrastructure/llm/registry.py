"""같은 조합은 한 번만 만듭니다.

어떻게 만드는지는 `models.py`에 있습니다. 여기는 몇 개 만드는지만 봅니다.
"""

from langchain_core.language_models import BaseChatModel

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm import models

__all__ = ["ModelRegistry"]


class ModelRegistry:
    """(model, effort)가 같으면 같은 인스턴스입니다. 노드마다 새로 만들지 않습니다."""

    def __init__(self, api_key: str | None = None, api_base: str | None = None) -> None:
        self._api_key = api_key or None
        self._api_base = api_base or None
        self._models: dict[tuple[str, str, int | None, int | None, str | None], BaseChatModel] = {}

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        max_completion_tokens: int | None = None,
        service_tier: str | None = None,
    ) -> BaseChatModel:
        key = (spec.model, spec.effort.value, max_retries, max_completion_tokens, service_tier)
        if key not in self._models:
            self._models[key] = models.build(
                spec,
                self._api_key,
                self._api_base,
                max_retries=max_retries,
                max_completion_tokens=max_completion_tokens,
                service_tier=service_tier,
            )
        return self._models[key]

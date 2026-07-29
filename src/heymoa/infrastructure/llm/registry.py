"""모델은 여기서만 만듭니다.

litellm이 provider를 가립니다. 모델 이름에 provider를 담고(`gpt-5`는 OpenAI,
`bedrock/...`은 Bedrock), 코드는 갈라지지 않습니다.
"""

from langchain_litellm import ChatLiteLLM

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["ModelRegistry"]

REQUEST_TIMEOUT_SECONDS = 120


class ModelRegistry:
    """(model, effort)가 같으면 같은 인스턴스입니다. 노드마다 새로 만들지 않습니다."""

    def __init__(self, api_key: str | None = None, api_base: str | None = None) -> None:
        self._api_key = api_key or None
        self._api_base = api_base or None
        self._models: dict[tuple[str, str], ChatLiteLLM] = {}

    def chat_model(self, spec: NodeSpec) -> ChatLiteLLM:
        key = (spec.model, spec.effort.value)
        if key not in self._models:
            self._models[key] = ChatLiteLLM(
                model=spec.model,
                api_key=self._api_key,
                api_base=self._api_base,
                model_kwargs={"reasoning_effort": spec.effort.value},
                request_timeout=REQUEST_TIMEOUT_SECONDS,
            )
        return self._models[key]

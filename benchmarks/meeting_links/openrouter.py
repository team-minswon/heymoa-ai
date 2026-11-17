"""운영과 같은 경로(OpenRouter Responses API)로 student 를 부릅니다. 실제 토큰과 지연을 재는 마지막 계측용입니다.

유료라 사용자 승인 뒤 한 번만 씁니다(10-10, 실험 키 잔액이 적음). 키는 `HEYMOA_EXPERIMENT_KEY` 이고
운영 키(`HEYMOA_OPENROUTER_KEY`)는 쓰지 않습니다. 허용 provider 는 운영 정책과 같습니다.
"""

import os
from typing import Any, Literal

from langchain_openai import ChatOpenAI

from heymoa.infrastructure.llm.gateway.client_factory import provider_routing

_BASE_URL = "https://openrouter.ai/api/v1"
_PROVIDERS = ("openai", "azure")
"""운영 heymoa.yml 의 allowed_providers 와 같은 값입니다."""


class OpenRouterRegistry:
    def __init__(self, model_name: str, effort: str) -> None:
        self._model_name = model_name
        self._effort = effort

    def chat_model(self, spec: object, **kwargs: object) -> "_Model":
        return _Model(self._model_name, self._effort)


class _Model:
    def __init__(self, model_name: str, effort: str) -> None:
        self._model_name = model_name
        self._effort = effort
        self._client = ChatOpenAI(
            model=f"openai/{model_name}",
            api_key=os.environ["HEYMOA_EXPERIMENT_KEY"],
            base_url=_BASE_URL,
            reasoning_effort=effort,
            timeout=180,
            use_responses_api=True,
            output_version="responses/v1",
            store=False,
            extra_body={"provider": provider_routing(_PROVIDERS, frozenset())},
        )

    def with_structured_output(
        self, schema: dict[str, Any], method: Literal["json_schema"]
    ) -> "_Structured":
        return _Structured(
            self._client.with_structured_output(schema, method=method, include_raw=True)
        )


class _Structured:
    def __init__(self, runnable: Any) -> None:
        self._runnable = runnable

    async def ainvoke(self, messages: list[Any]) -> dict[str, Any]:
        got = await self._runnable.ainvoke(messages)
        parsed = dict(got["parsed"] or {})
        usage = getattr(got["raw"], "usage_metadata", None) or {}
        parsed["__usage"] = {
            k: usage.get(k, 0) for k in ("input_tokens", "output_tokens", "total_tokens")
        }
        return parsed

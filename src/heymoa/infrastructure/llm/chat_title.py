"""`ChatTitleModel` 의 게이트웨이 구현입니다. 도구 없이 작은 모델에 한 번 묻습니다."""

from collections.abc import Mapping
from typing import Any

import httpx

from heymoa.application.interfaces.chat.title import ChatTitleModel, ChatTitleModelError
from heymoa.application.policies.chat import TitleSpec
from heymoa.infrastructure.llm.gateway.client_factory import provider_routing
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.web_search import RESPONSES_PATH

__all__ = ["GatewayChatTitles"]


class GatewayChatTitles(ChatTitleModel):
    def __init__(
        self,
        client: httpx.AsyncClient,
        spec: TitleSpec,
        *,
        prompts: PromptSource,
        providers: tuple[str, ...],
    ) -> None:
        self._client = client
        self._spec = spec
        self._prompts = prompts
        self._providers = spec.providers or providers

    async def draft(self, question: str, answer: str) -> str:
        spec = self._spec
        body = {
            "model": spec.model,
            "instructions": (await self._prompts.resolve(spec.prompt)).text,
            "input": _render(question, answer),
            "reasoning": {"effort": spec.effort.value},
            "max_output_tokens": spec.output_token_limit,
            "store": False,
            "provider": provider_routing(self._providers, spec.required_capabilities()),
        }
        try:
            response = await self._client.post(
                RESPONSES_PATH, json=body, timeout=spec.timeout_seconds
            )
            response.raise_for_status()
            return _text(response.json()["output"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise ChatTitleModelError(type(error).__name__) from error


def _render(question: str, answer: str) -> str:
    """제목 요청 입력을 씁니다. 답이 비면 질문만 싣습니다."""
    rendered = f"<question>\n{question}\n</question>"
    return f"{rendered}\n<answer>\n{answer}\n</answer>" if answer else rendered


def _text(output: list[Mapping[str, Any]]) -> str:
    return "".join(
        part.get("text") or ""
        for item in output
        if item.get("type") == "message"
        for part in item.get("content") or ()
        if part.get("type") == "output_text"
    )

"""`ChatTitleModel` 의 게이트웨이 구현입니다. 도구 없이 작은 모델에 한 번 묻습니다.

웹 검색과 같이 Responses 엔드포인트를 직접 부릅니다. 한 줄을 받는 데 LangChain 클라이언트와 콜백이
필요 없고, provider 라우팅과 학습 거부는 같은 `provider_routing` 으로 싣습니다.
"""

from collections.abc import Mapping
from typing import Any

import httpx

from heymoa.application.interfaces.chat_title import ChatTitleModel, ChatTitleModelError
from heymoa.application.policies.chat import TitleSpec
from heymoa.infrastructure.llm.models import provider_routing
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.web_search import RESPONSES_PATH

__all__ = ["GatewayChatTitles"]


class GatewayChatTitles(ChatTitleModel):
    def __init__(
        self,
        client: httpx.AsyncClient,
        spec: TitleSpec,
        *,
        base_url: str,
        api_key: str,
        prompts: PromptSource,
        providers: tuple[str, ...],
    ) -> None:
        self._client = client
        self._spec = spec
        self._url = base_url.rstrip("/") + RESPONSES_PATH
        self._headers = {"Authorization": f"Bearer {api_key}"}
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
                self._url, json=body, headers=self._headers, timeout=spec.timeout_seconds
            )
            response.raise_for_status()
            return _text(response.json()["output"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise ChatTitleModelError(type(error).__name__) from error


def _render(question: str, answer: str) -> str:
    """답이 비면(승인 카드·도구만 남은 턴) 질문만 싣습니다."""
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

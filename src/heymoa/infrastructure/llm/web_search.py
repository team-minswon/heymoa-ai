"""`WebSearch` 의 게이트웨이 구현입니다. 작은 모델 하나에 `openrouter:web_search` 를 붙여 한 번 묻습니다."""

from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from heymoa.application.interfaces.web_search import (
    WebSearch,
    WebSearchResult,
    WebSearchUnavailableError,
    WebSource,
)
from heymoa.application.policies.chat import WebSearchSpec
from heymoa.infrastructure.llm.gateway.client_factory import provider_routing
from heymoa.infrastructure.llm.prompts.source import PromptSource

__all__ = ["RESPONSES_PATH", "GatewayWebSearch"]

RESPONSES_PATH = "/responses"
"""게이트웨이 주소(`GATEWAY_BASE_URL`) 뒤에 붙는 경로입니다."""


class GatewayWebSearch(WebSearch):
    def __init__(
        self,
        client: httpx.AsyncClient,
        spec: WebSearchSpec,
        *,
        prompts: PromptSource,
        providers: tuple[str, ...],
    ) -> None:
        self._client = client
        self._spec = spec
        self._prompts = prompts
        self._providers = spec.providers or providers

    async def search(self, query: str) -> WebSearchResult:
        spec = self._spec
        instructions = (await self._prompts.resolve(spec.prompt)).text
        body = {
            "model": spec.model,
            "instructions": instructions,
            "input": query,
            "reasoning": {"effort": spec.effort.value},
            "store": False,
            "max_tool_calls": 1,
            "tools": [
                {
                    "type": "openrouter:web_search",
                    "parameters": {
                        "engine": spec.engine,
                        "mode": spec.mode,
                        "max_results": spec.max_results,
                        "max_total_results": spec.max_results,
                    },
                }
            ],
            "provider": provider_routing(self._providers, spec.required_capabilities()),
        }
        try:
            response = await self._client.post(
                RESPONSES_PATH, json=body, timeout=spec.timeout_seconds
            )
            response.raise_for_status()
            payload = response.json()
            return WebSearchResult(
                sources=_sources(payload["output"]),
                cost=float(payload["usage"].get("cost") or 0.0),
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise WebSearchUnavailableError(type(error).__name__) from error


def _sources(output: list[Mapping[str, Any]]) -> tuple[WebSource, ...]:
    """`url_citation` 주석에서 출처를 읽습니다. 같은 URL 은 처음 것 하나만 남깁니다."""
    found: dict[str, WebSource] = {}
    for note in _citations(output):
        url = _link(note.get("url"))
        if url and url not in found:
            found[url] = WebSource(
                title=note.get("title") or url, url=url, excerpt=note.get("content") or ""
            )
    return tuple(found.values())


def _link(url: object) -> str | None:
    """답에 링크로 실어도 되는 주소로 바꿉니다.

    http(s) 와 호스트가 있어야 하고, 마크다운 링크를 끊거나 태그로 읽히는 글자와 공백은
    퍼센트 인코딩합니다.

    Returns:
        쓸 수 없는 주소면 None 입니다.
    """
    if not isinstance(url, str):
        return None
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        return None
    return quote(url.strip(), safe=_URL_SAFE)


_URL_SAFE = "/:?#@!$&'*+,;=%-._~"
"""인코딩하지 않고 그대로 두는 글자입니다."""


def _citations(output: list[Mapping[str, Any]]) -> Iterator[Mapping[str, Any]]:
    for item in output:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or ():
            for note in part.get("annotations") or ():
                if note.get("type") == "url_citation":
                    yield note

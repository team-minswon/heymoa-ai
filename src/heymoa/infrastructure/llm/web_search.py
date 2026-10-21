"""`WebSearch` 의 게이트웨이 구현입니다. 작은 모델 하나에 `openrouter:web_search` 를 붙여 한 번 묻습니다.

LangChain 클라이언트를 거치지 않습니다. 그쪽은 서버 도구를 넘기기는 하지만 응답의 `usage.cost` 를
버려서, 턴 계측이 검색 비용을 셀 수 없습니다. 채팅과 같은 게이트웨이 키로 나갑니다.
"""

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
from heymoa.infrastructure.llm.models import provider_routing
from heymoa.infrastructure.llm.prompts import PromptSource

__all__ = ["RESPONSES_PATH", "GatewayWebSearch"]

RESPONSES_PATH = "/responses"
"""게이트웨이 주소(`GATEWAY_BASE_URL`, 채팅과 같은 `…/api/v1`) 뒤에 붙는 경로입니다."""


class GatewayWebSearch(WebSearch):
    def __init__(
        self,
        client: httpx.AsyncClient,
        spec: WebSearchSpec,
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

    async def search(self, query: str) -> WebSearchResult:
        spec = self._spec
        instructions = (await self._prompts.resolve(spec.prompt)).text
        body = {
            "model": spec.model,
            "instructions": instructions,
            "input": query,
            "reasoning": {"effort": spec.effort.value},
            "store": False,
            "max_tool_calls": 1,  # 검색 한 번이 서버 내부의 재검색 루프로 늘어나지 않게 합니다.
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
                self._url, json=body, headers=self._headers, timeout=spec.timeout_seconds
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
    """출처는 `url_citation` 주석에서만 읽습니다. 모델이 본문에 쓴 URL 은 출처가 아닙니다.

    같은 URL 이 여러 번 인용되면 처음 것 하나입니다.
    """
    found: dict[str, WebSource] = {}
    for note in _citations(output):
        url = _link(note.get("url"))
        if url and url not in found:
            found[url] = WebSource(
                title=note.get("title") or url, url=url, excerpt=note.get("content") or ""
            )
    return tuple(found.values())


def _link(url: object) -> str | None:
    """답에 링크로 실어도 되는 주소입니다. http(s) 와 호스트가 있어야 하고, 마크다운 링크를 끊거나
    태그로 읽히는 글자와 공백은 퍼센트 인코딩합니다. 아니면 그 출처를 버립니다."""
    if not isinstance(url, str):
        return None
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        return None
    return quote(url.strip(), safe=_URL_SAFE)


_URL_SAFE = "/:?#@!$&'*+,;=%-._~"
"""그대로 두는 글자입니다. 괄호·대괄호·꺾쇠·공백은 여기 없어 인코딩됩니다."""


def _citations(output: list[Mapping[str, Any]]) -> Iterator[Mapping[str, Any]]:
    for item in output:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or ():
            for note in part.get("annotations") or ():
                if note.get("type") == "url_citation":
                    yield note

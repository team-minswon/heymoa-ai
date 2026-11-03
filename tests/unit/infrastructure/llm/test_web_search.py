"""게이트웨이 웹 검색: 출처는 주석에서만 읽고, 비용을 돌려주고, 실패는 검색 불가로 옮깁니다."""

import json
from typing import Any

import httpx
import pytest

from heymoa.application.interfaces.web_search import WebSearchUnavailableError, WebSource
from heymoa.application.policies.chat import WebSearchSpec
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.web_search import GatewayWebSearch
from tests.factories.policies import WEB_SEARCH

SPEC = WebSearchSpec.model_validate(WEB_SEARCH)


def _citation(url: str, title: str = "제목", content: str = "발췌") -> dict[str, Any]:
    return {"type": "url_citation", "url": url, "title": title, "content": content}


def _payload(*annotations: dict[str, Any], cost: float = 0.0014) -> dict[str, Any]:
    return {
        "output": [
            {"type": "openrouter:web_search", "status": "completed"},
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "본문에만 있는 https://made-up.example 링크",
                        "annotations": list(annotations),
                    }
                ],
            },
        ],
        "usage": {"cost": cost},
    }


def _search(handler: Any) -> GatewayWebSearch:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GatewayWebSearch(
        client,
        SPEC,
        base_url="https://gateway/api/v1",
        api_key="key",
        prompts=StaticPrompts({"web/search": "찾습니다"}),
        providers=("openai",),
    )


async def test_출처는_url_citation_주석에서만_읽습니다() -> None:
    payload = _payload(_citation("https://a.example", "A", "가"))

    result = await _search(lambda request: httpx.Response(200, json=payload)).search("검색어")

    assert result.sources == (WebSource(title="A", url="https://a.example", excerpt="가"),)


async def test_같은_URL_은_한_번만_싣습니다() -> None:
    payload = _payload(_citation("https://a.example"), _citation("https://a.example"))

    result = await _search(lambda request: httpx.Response(200, json=payload)).search("검색어")

    assert len(result.sources) == 1


async def test_비용을_돌려줍니다() -> None:
    payload = _payload(cost=0.002)

    result = await _search(lambda request: httpx.Response(200, json=payload)).search("검색어")

    assert result.cost == 0.002


async def test_요청에_검색_서버_도구와_정책_값을_싣습니다() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/responses"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=_payload())

    await _search(handler).search("검색어")

    assert seen[0]["max_tool_calls"] == 1
    assert seen[0]["provider"]["data_collection"] == "deny"
    assert "zdr" not in seen[0]["provider"]
    assert seen[0]["tools"] == [
        {
            "type": "openrouter:web_search",
            "parameters": {
                "engine": "native",
                "mode": "fast",
                "max_results": 5,
                "max_total_results": 5,
            },
        }
    ]


@pytest.mark.parametrize("engine", ["exa", "parallel", "auto"])
def test_내장_검색_밖의_엔진은_설정에서_막습니다(engine: str) -> None:
    with pytest.raises(ValueError, match="engine"):
        WebSearchSpec.model_validate({**WEB_SEARCH, "engine": engine})


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"output": []}),
    ],
)
async def test_실패는_검색_불가입니다(response: httpx.Response) -> None:
    with pytest.raises(WebSearchUnavailableError):
        await _search(lambda request: response).search("검색어")


async def test_시간_초과도_검색_불가입니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(WebSearchUnavailableError):
        await _search(handler).search("검색어")


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,x",
        "https://",
        "ftp://a.example/x",
        "https://a.example/\nx",
    ],
)
async def test_http_가_아닌_주소의_출처는_버립니다(url: str) -> None:
    payload = _payload(_citation(url))

    result = await _search(lambda request: httpx.Response(200, json=payload)).search("검색어")

    assert result.sources == ()


async def test_링크를_끊는_글자는_인코딩합니다() -> None:
    payload = _payload(_citation("https://a.example/x)<b> y]"))

    result = await _search(lambda request: httpx.Response(200, json=payload)).search("검색어")

    assert result.sources[0].url == "https://a.example/x%29%3Cb%3E%20y%5D"

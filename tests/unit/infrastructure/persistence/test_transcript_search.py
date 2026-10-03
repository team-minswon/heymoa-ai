"""검색이 **어떻게** 실패하는가.

임베딩이나 색인이 답하지 않을 때 구현 쪽 예외가 그대로 올라가면, 그 도구를 부른 턴이
통째로 죽습니다 — 한 메시지에 실린 형제 호출의 결과까지 같이 버려집니다. port가
약속한 `SearchUnavailableError`로 좁혀지는지를 봅니다.
"""

from typing import Any

import httpx
import openai
import pytest

from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.persistence.search import TranscriptVectorDao

SCOPE = NoteScopeVo("w1", ("n1",))


class _Embeddings:
    """임베딩 대역입니다. `fails`를 주면 그것을 올립니다."""

    model = "fake-embedding"

    def __init__(self, fails: Exception | None = None) -> None:
        self._fails = fails

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    async def aembed_query(self, text: str) -> list[float]:
        if self._fails:
            raise self._fails
        return [0.0] * 1536


class _FailingDatabase:
    """트랜잭션을 돌리려 하면 `fails` 를 올리는 DB 관문 대역입니다."""

    def __init__(self, fails: Exception) -> None:
        self._fails = fails

    async def run(self, *_: Any) -> Any:
        raise self._fails


def _provider_down(message: str) -> openai.APIConnectionError:
    """임베딩 게이트웨이가 답하지 않을 때 제공자 SDK 가 내는 오류입니다."""
    return openai.APIConnectionError(
        message=message, request=httpx.Request("POST", "https://gateway.test/embeddings")
    )


def _search(embeddings: _Embeddings, database: Any = None) -> TranscriptVectorDao:
    return TranscriptVectorDao(database, embeddings)


async def test_임베딩이_터지면_검색_실패로_좁힌다() -> None:
    search = _search(_Embeddings(_provider_down("openai가 응답하지 않습니다")))

    with pytest.raises(SearchUnavailableError):
        await search.find_similar(SCOPE, "결제", 5)


async def test_우리_코드의_버그는_좁히지_않고_올린다() -> None:
    """버그를 검색 실패로 바꾸면 일시 장애처럼 보여 아무도 고치지 않습니다. 도구 경계가 로그를 남깁니다."""
    search = _search(_Embeddings(TypeError("인자가 틀렸습니다")))

    with pytest.raises(TypeError):
        await search.find_similar(SCOPE, "결제", 5)


async def test_색인이_터지면_검색_실패로_좁힌다() -> None:
    search = _search(_Embeddings(), _FailingDatabase(StorageUnavailableError("끊겼습니다")))

    with pytest.raises(SearchUnavailableError) as caught:
        await search.find_similar(SCOPE, "결제", 5)

    assert str(caught.value) == "StorageUnavailableError"


async def test_실패_문구에_질의를_싣지_않는다() -> None:
    """예외 원문을 그대로 실으면 질의와 전사 본문이 일반 로그에 섞입니다."""
    search = _search(_Embeddings(_provider_down("결제 실패율 4% 논의")))

    with pytest.raises(SearchUnavailableError) as caught:
        await search.find_similar(SCOPE, "결제", 5)

    assert str(caught.value) == "APIConnectionError"


async def test_원인은_cause로_남긴다() -> None:
    """문구에서 뺀 원문을 어디서도 못 보면 디버깅이 막힙니다."""
    cause = _provider_down("openai가 응답하지 않습니다")
    search = _search(_Embeddings(cause))

    with pytest.raises(SearchUnavailableError) as caught:
        await search.find_similar(SCOPE, "결제", 5)

    assert caught.value.__cause__ is cause


async def test_범위가_비면_아무것도_안_부른다() -> None:
    """빈 범위에 임베딩을 태우면 돈만 씁니다."""
    search = _search(_Embeddings(_provider_down("불리면 안 됩니다")))

    assert await search.find_similar(NoteScopeVo("w1", ()), "결제", 5) == []

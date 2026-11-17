"""묶음 임베딩이 거절되면 한 줄씩 다시 물어 거절된 줄만 가립니다."""

import httpx
import pytest

from heymoa.infrastructure.persistence.search.embedding_rejection import embed_each_or_abandon


def _status(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://gateway/embeddings")
    return httpx.HTTPStatusError(
        "failed", request=request, response=httpx.Response(code, request=request)
    )


class _Embeddings:
    model = "fake"

    def __init__(self, bad: str, error: Exception) -> None:
        self.bad = bad
        self.error = error
        self.calls: list[list[str]] = []

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.bad in texts:
            raise self.error
        return [[float(len(text))] for text in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [float(len(text))]


async def test_거절된_줄만_None_이고_나머지는_벡터입니다() -> None:
    embeddings = _Embeddings("나쁨", _status(400))

    vectors = await embed_each_or_abandon(embeddings, ["좋음", "나쁨"])

    assert vectors == [[2.0], None]


@pytest.mark.parametrize("code", [402, 409, 503], ids=["크레딧 부족", "바쁨", "일시 실패"])
async def test_입력_거절이_아니면_가리지_않고_올립니다(code: int) -> None:
    embeddings = _Embeddings("나쁨", _status(code))

    with pytest.raises(httpx.HTTPStatusError):
        await embed_each_or_abandon(embeddings, ["좋음", "나쁨"])


async def test_거절이_없으면_한_번만_묻습니다() -> None:
    embeddings = _Embeddings("없음", _status(400))

    await embed_each_or_abandon(embeddings, ["가", "나"])

    assert embeddings.calls == [["가", "나"]]

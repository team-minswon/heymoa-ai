"""임베딩 클라이언트를 어떻게 만드는가. 실제 호출은 하지 않습니다.

**인자 이름을 검사 도구가 못 봅니다.** `model_validate`로 넘기기 때문이고, 이름이
틀리면 langchain이 조용히 `model_kwargs`로 옮겨서 런타임에도 안 걸립니다. 네 값이
제자리에 들어갔는지 보는 것이 그 자리를 메우는 유일한 방법입니다.
"""

import json
from typing import Any

import httpx
from pydantic import SecretStr

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.llm.embeddings import build_embeddings

SPEC = EmbeddingSpec(model="openai/text-embedding-3-small", timeout_seconds=20, max_chunk_size=500)
BASE_URL = "https://gw.example/api/v1"
PROVIDERS = ("openai", "azure")


def test_모델_이름이_들어간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL, PROVIDERS).model == SPEC.model


def test_키가_들어간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL, PROVIDERS).openai_api_key == SecretStr(
        "sk-test"
    )


def test_채팅과_같은_주소로_나간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL, PROVIDERS).openai_api_base == BASE_URL


def test_타임아웃이_정책에서_들어간다() -> None:
    """안 들어가면 긴 회의의 색인이 바깥 상한에 먼저 닿고 원인이 안 남습니다."""
    assert (
        build_embeddings(SPEC, "sk-test", BASE_URL, PROVIDERS).request_timeout
        == SPEC.timeout_seconds
    )


def test_이름이_틀린_인자가_model_kwargs로_흘러가지_않는다() -> None:
    """이름이 틀리면 여기 담깁니다. **일부러 넣은 `extra_body` 하나뿐**이어야 나머지가
    다 제자리로 갔다는 뜻입니다."""
    embeddings = build_embeddings(SPEC, "sk-test", BASE_URL, PROVIDERS)

    assert set(embeddings.model_kwargs) == {"extra_body"}


def _sent_body() -> dict[str, Any]:
    """**실제로 나가는 HTTP 본문입니다.** 전사가 임베딩으로도 나가므로 여기도 범위를
    들고 가야 합니다. 인스턴스에 값이 붙는 것과 본문에 실리는 것은 다릅니다."""
    sent: dict[str, Any] = {}

    def capture(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            request=request,
            json={
                "object": "list",
                "model": SPEC.model,
                "data": [{"object": "embedding", "index": 0, "embedding": [0.0, 1.0]}],
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            },
        )

    embeddings = build_embeddings(
        SPEC,
        "sk-test",
        BASE_URL,
        PROVIDERS,
        http_client=httpx.Client(transport=httpx.MockTransport(capture)),
    )
    embeddings.embed_query("회의 원문")
    return sent


def test_허용_목록이_요청_본문에_실린다() -> None:
    """**전사 원문이 임베딩으로도 나갑니다.** 목록을 안 실으면 게이트웨이가 목록 밖
    provider 로 보낼 수 있고, 실제로 이 모델은 azure 도 서빙합니다."""
    assert _sent_body()["provider"]["only"] == list(PROVIDERS)


def test_임베딩은_require_parameters_를_안_켠다() -> None:
    """보장할 기능이 없는 자리입니다. 게이트웨이가 임베딩 모델의 능력을 신고하지 않아,
    켜면 라우팅만 0 이 되고 색인이 통째로 멈춥니다."""
    assert "require_parameters" not in _sent_body()["provider"]

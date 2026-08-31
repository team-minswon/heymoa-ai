"""임베딩 클라이언트를 어떻게 만드는가. 실제 호출은 하지 않습니다.

**인자 이름을 검사 도구가 못 봅니다.** `model_validate`로 넘기기 때문이고, 이름이
틀리면 langchain이 조용히 `model_kwargs`로 옮겨서 런타임에도 안 걸립니다. 네 값이
제자리에 들어갔는지 보는 것이 그 자리를 메우는 유일한 방법입니다.
"""

from pydantic import SecretStr

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.llm.embeddings import build_embeddings

SPEC = EmbeddingSpec(model="openai/text-embedding-3-small", timeout_seconds=20, max_chunk_size=500)
BASE_URL = "https://gw.example/api/v1"


def test_모델_이름이_들어간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL).model == SPEC.model


def test_키가_들어간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL).openai_api_key == SecretStr("sk-test")


def test_채팅과_같은_주소로_나간다() -> None:
    assert build_embeddings(SPEC, "sk-test", BASE_URL).openai_api_base == BASE_URL


def test_타임아웃이_정책에서_들어간다() -> None:
    """안 들어가면 긴 회의의 색인이 바깥 상한에 먼저 닿고 원인이 안 남습니다."""
    assert build_embeddings(SPEC, "sk-test", BASE_URL).request_timeout == SPEC.timeout_seconds


def test_아무것도_model_kwargs로_흘러가지_않는다() -> None:
    """이름이 틀리면 여기 담깁니다. 비어 있어야 넷이 다 제자리로 갔다는 뜻입니다."""
    assert build_embeddings(SPEC, "sk-test", BASE_URL).model_kwargs == {}

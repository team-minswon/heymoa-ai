"""임베딩 클라이언트를 어떻게 만드는가. 실제 호출은 하지 않습니다.

**인자 이름을 검사 도구가 못 봅니다.** `model_validate`로 넘기기 때문이고, 이름이
틀리면 langchain이 조용히 `model_kwargs`로 옮겨서 런타임에도 안 걸립니다. 네 값이
제자리에 들어갔는지 보는 것이 그 자리를 메우는 유일한 방법입니다.
"""

from pydantic import SecretStr

from heymoa.infrastructure.llm.embeddings import (
    DUMMY_KEY,
    EMBEDDING_TIMEOUT_SECONDS,
    build_embeddings,
)

MODEL = "text-embedding-3-small"


def test_모델_이름이_들어간다() -> None:
    assert build_embeddings(MODEL, "sk-test").model == MODEL


def test_키가_들어간다() -> None:
    assert build_embeddings(MODEL, "sk-test").openai_api_key == SecretStr("sk-test")


def test_base_url이_들어간다() -> None:
    embeddings = build_embeddings(MODEL, "sk-test", "https://gw.example/v1")

    assert embeddings.openai_api_base == "https://gw.example/v1"


def test_타임아웃이_들어간다() -> None:
    """안 들어가면 긴 회의의 색인이 바깥 상한에 먼저 닿고 원인이 안 남습니다."""
    assert build_embeddings(MODEL, "sk-test").request_timeout == EMBEDDING_TIMEOUT_SECONDS


def test_아무것도_model_kwargs로_흘러가지_않는다() -> None:
    """이름이 틀리면 여기 담깁니다. 비어 있어야 넷이 다 제자리로 갔다는 뜻입니다."""
    assert build_embeddings(MODEL, "sk-test", "https://gw.example/v1").model_kwargs == {}


def test_키가_비면_더미로_뜬다() -> None:
    """키를 안 보는 게이트웨이 구성입니다. 빈 키로는 클라이언트가 생성을 거절합니다."""
    assert build_embeddings(MODEL, "").openai_api_key == SecretStr(DUMMY_KEY)


def test_빈_base_url은_기본_엔드포인트로_돌아간다() -> None:
    """`.env.example`을 그대로 복사하면 빈 문자열로 들어옵니다."""
    assert build_embeddings(MODEL, "sk-test", "").openai_api_base is None

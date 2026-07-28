"""병합 뒤 도착한 codex 재리뷰에서 놓친 지적들의 회귀 테스트.

각 테스트는 **그 지적이 실재함을 재현**합니다 — 고치기 전 코드로 돌리면 빨개집니다.
"""

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.messages import ToolMessage
from pydantic import SecretStr

from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.infrastructure.chat.events import _finished, mark_failure
from heymoa_ai.infrastructure.chat.tools.result import ToolResult, failure, success
from heymoa_ai.infrastructure.config import LlmSettings, Settings
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.llm import build_embeddings
from heymoa_ai.presentation.app import create_app


# ── PR#4: 검증 예외 원문이 로그로 새지 않는다 ──────────────────────────
async def test_컨텍스트_검증_실패에_전사가_안_섞인다() -> None:
    """`ValidationError` 문자열에는 검증 실패한 `data`(전사)가 통째로 담깁니다.

    그게 예외 메시지로 올라가면 `graph.py`의 서비스 로그에 회의 녹취가 섞입니다.
    """
    secret = "LEAK42"  # noqa: S105 — 유출 마커입니다. 짧게 둡니다 — pydantic이 긴 input_value repr을 잘라서, 길면 유출을 못 봅니다
    body = {"success": True, "data": {"transcript": [{"text": secret}]}, "error": None}
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)),
        base_url="http://server",
    )
    client = HttpContextClient(http, token="t")  # noqa: S106

    with pytest.raises(ContextUnavailableError) as caught:
        await client.note_context("N1")

    assert secret not in str(caught.value), "예외 메시지에 전사가 새어 로그로 갑니다"


# ── PR#5: vLLM 구성이 임베딩 키 없이도 기동한다 ──────────────────────
def test_vllm은_키_없이_임베딩_클라이언트를_만든다() -> None:
    """lifespan이 항상 `build_embeddings`를 부르는데, 키가 비면 생성 자체가 실패해서
    임베딩이 아니라 **앱 기동이** 죽습니다."""
    # **키를 명시적으로 비웁니다.** 안 그러면 `.env`의 실제 키가 새어 들어와 무의미해집니다
    # (실제 vLLM 배포에는 OPENAI_API_KEY가 없습니다).
    settings = LlmSettings(
        provider="vllm",
        base_url="http://vllm/v1",
        api_key=SecretStr(""),
    )

    embeddings = build_embeddings(settings)  # 안 터지면 통과

    assert embeddings.model == settings.embedding_model


# ── PR#7-b: 실패한 도구 결과가 error로 나간다 ─────────────────────────
def _message(payload: tuple[str, ToolResult]) -> ToolMessage:
    """`ToolNode`가 `content_and_artifact` 도구 결과로 만드는 것과 같은 모양입니다."""
    content, artifact = payload
    return ToolMessage(content=content, tool_call_id="c1", artifact=artifact)


def test_도구가_알린_실패가_error_status로_바뀐다() -> None:
    """성패가 타입에 있습니다 — 실패 문구가 늘어도 안 놓칩니다."""
    failed = _message(failure("이슈를 만들지 못했습니다."))

    marked = mark_failure(failed)

    assert marked.status == "error"
    assert str(marked.content) == "이슈를 만들지 못했습니다.", "모델은 깨끗한 문구만 봅니다"
    assert _finished(marked).status == "error"


def test_정상_도구_결과는_success다() -> None:
    ok = _message(success("APP-1 이슈를 만들었습니다: http://x/1", url="http://x/1"))

    assert mark_failure(ok).status != "error"
    assert _finished(ok).status == "success"
    assert _finished(ok).url == "http://x/1"


def test_url은_본문_추측이_아니라_도구가_정한다() -> None:
    """조회 결과에 남의 링크가 섞여 있어도 "만든 리소스"로 나가면 안 됩니다."""
    listing = _message(success("- APP-1 배포 수정 (Todo) http://x/1"))

    assert _finished(listing).url is None


def test_빈_결과는_실패가_아니다() -> None:
    """ "그 제목으로 찾은 이슈가 없습니다"는 정상 응답입니다."""
    empty = _message(success("그 제목으로 찾은 이슈가 없습니다."))

    assert _finished(empty).status == "success"


# ── PR#7-a: 404가 계약의 ErrorResponse 형식이다 ──────────────────────
def _app() -> FastAPI:
    app = create_app(Settings(llm=LlmSettings(api_key=SecretStr("sk-test"))))
    return app


async def test_승인_404가_code_message_본문이다() -> None:
    """계약이 404를 `{code, message}`로 정했습니다. FastAPI 기본 `{detail}`이면 server가
    이 엔드포인트 에러 모델대로 파싱하지 못합니다."""
    app = _app()

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://ai"
        ) as client:
            response = await client.post(
                "/internal/v1/agent-chats/0CHAT/approvals/없는id",
                json={"decision": "APPROVED"},
            )

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert "detail" not in body
    assert isinstance(body["message"], str)


# ── APP-267: checkpoint 왕복 뒤에도 성패를 읽는다 ──────────────────────
def test_artifact가_checkpoint_왕복으로_dict가_돼도_실패를_읽는다() -> None:
    """`JsonPlusSerializer`가 dataclass를 dict로 바꿉니다.

    `isinstance`만 보면 재개된 대화에서 실패한 도구가 조용히 success로 보입니다.
    """
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    failed = _message(failure("이슈를 만들지 못했습니다."))
    serializer = JsonPlusSerializer()
    restored = serializer.loads_typed(serializer.dumps_typed([failed]))[0]

    assert not isinstance(restored.artifact, ToolResult), "전제가 깨졌으면 이 테스트가 무의미합니다"
    assert _finished(restored).status == "error"
    assert mark_failure(restored).status == "error"

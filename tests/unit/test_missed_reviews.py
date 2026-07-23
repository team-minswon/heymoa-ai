"""병합 뒤 도착한 codex 재리뷰에서 놓친 지적들의 회귀 테스트.

각 테스트는 **그 지적이 실재함을 재현**합니다 — 고치기 전 코드로 돌리면 빨개집니다.
"""

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from langchain_core.messages import ToolMessage

from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.infrastructure.chat.graph import _demark, _finished
from heymoa_ai.infrastructure.chat.tools.external import (
    TOOL_ERROR_MARK,
    strip_error_mark,
    tool_error,
)
from heymoa_ai.infrastructure.config import Settings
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
    settings = Settings(
        llm_provider="vllm",
        llm_base_url="http://vllm/v1",
        openai_api_key="",  # type: ignore[arg-type]
    )

    embeddings = build_embeddings(settings)  # 안 터지면 통과

    assert embeddings.model == settings.embedding_model


# ── PR#7-b: 실패한 도구 결과가 error로 나간다 ─────────────────────────
def test_도구_실패_마커가_error_status로_바뀐다() -> None:
    """문자열 접두 대신 마커 하나로 성패를 가립니다 — 실패 문구가 늘어도 안 놓칩니다."""
    failed = ToolMessage(content=tool_error("이슈를 만들지 못했습니다."), tool_call_id="c1")

    demarked = _demark(failed)

    assert demarked.status == "error"
    assert TOOL_ERROR_MARK not in str(demarked.content), "마커가 모델·checkpoint로 샙니다"
    assert _finished(demarked).status == "error"


def test_정상_도구_결과는_success다() -> None:
    ok = ToolMessage(content="APP-1 이슈를 만들었습니다: http://x/1", tool_call_id="c1")

    assert _demark(ok).status != "error"
    assert _finished(ok).status == "success"
    assert _finished(ok).url == "http://x/1"


def test_빈_결과는_실패가_아니다() -> None:
    """ "그 제목으로 찾은 이슈가 없습니다"는 정상 응답입니다 — 마커가 없습니다."""
    marked, text = strip_error_mark("그 제목으로 찾은 이슈가 없습니다.")

    assert marked is False
    assert text == "그 제목으로 찾은 이슈가 없습니다."


# ── PR#7-a: 404가 계약의 ErrorResponse 형식이다 ──────────────────────
def _app() -> FastAPI:
    app = create_app(Settings(openai_api_key="sk-test"))  # type: ignore[arg-type]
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

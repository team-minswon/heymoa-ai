"""GitHub 도구 사슬과 실패 문구.

**예전에는 생성 하나뿐이었습니다.** 저장소를 찾는 도구가 없어서 모델이 `owner/name`을
지어내야 했고, 실패하면 `HTTPStatusError`로 뭉개져 사용자는 이유를 못 봤습니다.
이 파일이 그 둘을 봅니다.
"""

from typing import Any

import httpx
from langchain.tools import ToolRuntime

from heymoa_ai.domain.entities.chat import ChatTurn
from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.providers import github
from heymoa_ai.infrastructure.chat.tools.result import ToolResult
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore

TOKEN = "github-token"  # noqa: S105 — 테스트용 더미입니다


def _deps(handler: Any) -> ChatDeps:
    return ChatDeps(
        context_client=HttpContextClient(httpx.AsyncClient(), token="t"),  # noqa: S106
        embeddings=None,
        store=PgEmbeddingStore(None),  # type: ignore[arg-type]
        external_transport=httpx.MockTransport(handler),
    )


def _runtime() -> ToolRuntime[ChatContext]:
    """그래프 밖에서 도구를 돌립니다.

    `ToolRuntime`은 보통 `ToolNode`가 주입하지만, 여기서는 도구 하나의 HTTP 왕복만
    보므로 직접 만듭니다. 도구가 읽는 것은 `context.turn`뿐입니다.
    """
    context = ChatContext(
        turn=ChatTurn(
            chat_id="0CHAT00000001",
            message="이슈 만들어 주세요",
            scope="workspace",
            workspace_id="0WS0000000001",
            credentials={"github": TOKEN},
        )
    )
    return ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


async def _run(build: Any, handler: Any, **kwargs: Any) -> ToolResult:
    """도구를 한 번 돌리고 artifact를 돌려줍니다."""
    call = {
        "type": "tool_call",
        "id": "c1",
        "name": "t",
        "args": {**kwargs, "runtime": _runtime()},
    }
    message = await build(_deps(handler)).ainvoke(call)
    artifact = ToolResult.of(message.artifact)
    assert artifact is not None, "도구가 artifact를 안 실었습니다"
    return artifact


# ── 사슬: 저장소를 찾아 이슈를 만든다 ─────────────────────────────────


async def test_저장소_목록을_돌려준다() -> None:
    """**이게 없어서 모델이 `owner/name`을 지어내야 했습니다.**"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user/repos"
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(
            200,
            json=[
                {"full_name": "team/heymoa-ai", "private": True},
                {"full_name": "team/docs", "private": False},
            ],
        )

    result = await _run(github.build_list_repos, handler)

    assert not result.failed
    assert "team/heymoa-ai" in result.text
    assert "private" in result.text


async def test_저장소가_없으면_실패가_아니다() -> None:
    result = await _run(github.build_list_repos, lambda _: httpx.Response(200, json=[]))

    assert not result.failed
    assert "없습니다" in result.text


async def test_이슈를_만들면_url을_명시한다() -> None:
    """SSE `url`은 본문 추측이 아니라 도구가 정합니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/team/heymoa-ai/issues"
        return httpx.Response(
            201, json={"number": 7, "html_url": "https://github.com/team/heymoa-ai/issues/7"}
        )

    result = await _run(
        github.build_create_issue, handler, repo="team/heymoa-ai", title="배포 수정"
    )

    assert not result.failed
    assert result.url == "https://github.com/team/heymoa-ai/issues/7"


async def test_이슈를_검색한다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search/issues"
        assert "type:issue" in request.url.params["q"]
        assert "repo:team/heymoa-ai" in request.url.params["q"]
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "number": 3,
                        "title": "배포 스크립트",
                        "state": "open",
                        "html_url": "https://github.com/team/heymoa-ai/issues/3",
                    }
                ]
            },
        )

    result = await _run(github.build_search_issues, handler, term="배포", repo="team/heymoa-ai")

    assert not result.failed
    assert "#3" in result.text


# ── 실패 문구: 사용자가 이유를 본다 ───────────────────────────────────


async def test_422의_검증_메시지가_사용자에게_닿는다() -> None:
    """**예전에는 `HTTPStatusError`로 뭉개졌습니다.** 무엇이 틀렸는지 아무도 몰랐습니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={
                "message": "Validation Failed",
                "errors": [{"field": "title", "message": "title is too long"}],
            },
        )

    result = await _run(github.build_create_issue, handler, repo="team/x", title="긴 제목")

    assert result.failed
    assert "Validation Failed" in result.text
    assert "title is too long" in result.text


async def test_404는_권한_없음도_함께_말한다() -> None:
    """GitHub은 접근 권한이 없는 저장소도 404로 가립니다.

    **표준 본문이 `{"message": "Not Found"}` 하나입니다.** 그대로 옮기면 유저가
    있지도 않은 오타를 찾습니다. `or`로 느슨하게 단언하면 이 결함을 못 잡습니다.
    """
    result = await _run(
        github.build_create_issue,
        lambda _: httpx.Response(404, json={"message": "Not Found"}),
        repo="team/없는저장소",
        title="제목",
    )

    assert result.failed
    assert "권한" in result.text, f"권한 가능성을 안 알려줍니다: {result.text}"
    assert "Not Found" in result.text, "GitHub이 준 문구도 남겨야 원인을 좁힐 수 있습니다"


async def test_401은_다시_연결하라고_말한다() -> None:
    result = await _run(
        github.build_list_repos, lambda _: httpx.Response(401, json={"message": "Bad credentials"})
    )

    assert result.failed
    assert "다시 연결" in result.text


async def test_오류_본문이_JSON이_아니어도_안_터진다() -> None:
    """GitHub이 502를 HTML로 돌려주는 경우가 있습니다."""
    result = await _run(
        github.build_list_repos, lambda _: httpx.Response(502, text="<html>bad gateway</html>")
    )

    assert result.failed
    assert "502" in result.text


async def test_200인데_JSON이_아니면_빈_결과로_안_둔갑한다() -> None:
    """**외부 장애가 "저장소가 없습니다"로 보이면 안 됩니다.**

    프록시가 200과 함께 HTML을 주는 경우입니다. `None`으로 삼키면 호출부가 빈 목록으로
    치환해서 정상 응답처럼 보입니다. Linear의 거짓 빈 결과와 같은 종류입니다.
    """
    result = await _run(
        github.build_list_repos, lambda _: httpx.Response(200, text="<html>proxy</html>")
    )

    assert result.failed, f"장애가 정상 빈 결과로 둔갑했습니다: {result.text}"
    assert "실패" in result.text


async def test_저장소가_많으면_잘렸다고_말한다() -> None:
    """**모델이 "전부다"라고 믿으면 목록에 없는 저장소 이름을 지어냅니다.**

    전부 긁어오지 않는 이유는 도구 결과가 checkpoint에 남아 후속 턴마다 실리기
    때문입니다. 대신 잘렸다는 것과 사용자에게 물어보라는 것을 알려줍니다.
    """
    full_page = [{"full_name": f"team/repo{i}", "private": False} for i in range(100)]

    result = await _run(github.build_list_repos, lambda _: httpx.Response(200, json=full_page))

    assert not result.failed
    assert "owner/name" in result.text, "잘렸을 때 무엇을 해야 하는지 안 알려줍니다"


async def test_저장소가_적으면_잘렸다는_말을_안_붙인다() -> None:
    result = await _run(
        github.build_list_repos,
        lambda _: httpx.Response(200, json=[{"full_name": "team/a", "private": False}]),
    )

    assert "owner/name" not in result.text


async def test_목록_자리에_딕셔너리가_오면_실패다() -> None:
    """프록시가 200과 함께 `{"message": "upstream error"}`를 주는 경우입니다.

    빈 목록으로 치환하면 외부 장애가 "저장소가 없습니다"로 보입니다.
    """
    result = await _run(
        github.build_list_repos,
        lambda _: httpx.Response(200, json={"message": "upstream error"}),
    )

    assert result.failed, f"장애가 정상 빈 결과로 둔갑했습니다: {result.text}"


async def test_목록_항목이_딕셔너리가_아니면_실패다() -> None:
    """**바깥 목록만 보면 은폐가 한 겹 안쪽에 남습니다.**

    `["upstream error"]`를 항목 필터로 걸러내면 빈 문자열 성공이 되어 모델이
    "결과가 없다"로 읽습니다. 렌더 자리에서 거르지 않고 경계에서 한 번에 봅니다.
    """
    result = await _run(
        github.build_list_repos, lambda _: httpx.Response(200, json=["upstream error"])
    )

    assert result.failed, f"장애가 빈 목록으로 둔갑했습니다: {result.text!r}"


async def test_검색_항목이_딕셔너리가_아니면_실패다() -> None:
    result = await _run(
        github.build_search_issues,
        lambda _: httpx.Response(200, json={"items": ["upstream error"]}),
        term="배포",
    )

    assert result.failed

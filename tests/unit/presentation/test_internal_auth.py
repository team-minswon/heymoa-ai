"""기존 내부 경로의 호출자 확인. 설정이 꺼져 있으면 막지 않고 보고만 하고, 켜면 막습니다."""

from typing import Any

from httpx import ASGITransport, AsyncClient

from heymoa.presentation.internal_auth import INTERNAL_TOKEN_HEADER, InternalAuth
from tests.doubles.app import app_with
from tests.unit.presentation.chatbot.test_routes import MESSAGES, _message
from tests.unit.presentation.test_prompt_router import _Prompts

TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다


class _Reports:
    def __init__(self) -> None:
        self.seen: list[tuple[str, str, bool]] = []

    def __call__(self, route: str, reason: str, blocked: bool) -> None:
        self.seen.append((route, reason, blocked))


async def _get(app: Any, path: str, headers: dict[str, str] | None = None) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, headers=headers)


def _app(*, enforced: bool, reports: _Reports | None = None) -> Any:
    auth = InternalAuth(TOKEN, enforced, reports or _Reports())
    return app_with(prompts=_Prompts(), auth=auth)


async def test_꺼져_있으면_토큰_없이도_지금처럼_통과한다() -> None:
    response = await _get(_app(enforced=False), "/internal/v1/prompts")

    assert response.status_code == 200


async def test_꺼져_있어도_통과하지_못했을_요청을_보고한다() -> None:
    reports = _Reports()

    await _get(_app(enforced=False, reports=reports), "/internal/v1/prompts")

    assert reports.seen == [("/internal/v1/prompts", "missing", False)]


async def test_꺼져_있어도_틀린_토큰을_보고한다() -> None:
    reports = _Reports()

    await _get(
        _app(enforced=False, reports=reports),
        "/internal/v1/prompts",
        {INTERNAL_TOKEN_HEADER: "wrong"},
    )

    assert reports.seen == [("/internal/v1/prompts", "mismatch", False)]


async def test_보고하는_경로는_id_가_아니라_경로_템플릿이다() -> None:
    """실제 경로를 실으면 채팅 id 마다 지표 계열이 하나씩 생깁니다."""
    reports = _Reports()
    app = app_with(auth=InternalAuth(TOKEN, False, reports))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/internal/v1/agent-chats/0K9GVJT2C4C0A/messages", json={})

    assert [route for route, _, _ in reports.seen] == ["/internal/v1/agent-chats/{chatId}/messages"]


async def test_켜면_토큰_없는_요청을_401_로_막는다() -> None:
    response = await _get(_app(enforced=True), "/internal/v1/prompts")

    assert (response.status_code, response.json()["code"]) == (401, "UNAUTHORIZED")


async def test_켜도_맞는_토큰이면_통과한다() -> None:
    response = await _get(
        _app(enforced=True), "/internal/v1/prompts", {INTERNAL_TOKEN_HEADER: TOKEN}
    )

    assert response.status_code == 200


async def test_켜면_틀린_토큰도_막는다() -> None:
    response = await _get(
        _app(enforced=True), "/internal/v1/prompts", {INTERNAL_TOKEN_HEADER: "wrong"}
    )

    assert response.status_code == 401


async def test_설정된_토큰이_비면_어떤_토큰도_통과하지_못한다() -> None:
    app = app_with(prompts=_Prompts(), auth=InternalAuth("", enforced=True))

    response = await _get(app, "/internal/v1/prompts", {INTERNAL_TOKEN_HEADER: "anything"})

    assert response.status_code == 401


async def test_health_는_토큰_없이_열린다() -> None:
    response = await _get(_app(enforced=True), "/health")

    assert response.status_code == 200


async def test_켜면_채팅_턴_시작도_토큰_없이_401_이다() -> None:
    """검색 경로가 아닌 기존 경로 중 server 가 가장 자주 부르는 자리입니다. 본문 검증보다 먼저 막힙니다."""
    app = app_with(auth=InternalAuth(TOKEN, enforced=True))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(MESSAGES, json=_message())

    assert response.status_code == 401

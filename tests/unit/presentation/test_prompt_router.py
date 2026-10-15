"""프롬프트 경로 — 조회 모양과, 후보 등록이 lab 에서만 열리는지 봅니다."""

from datetime import UTC, datetime
from typing import Any

from httpx import ASGITransport, AsyncClient

from heymoa.application.dto.prompts import (
    PromptActivationDto,
    PromptCatalogDto,
    PromptOrigin,
    PromptVersionDto,
)
from tests.doubles.app import app_with

NOW = datetime(2026, 10, 15, tzinfo=UTC)
ACTIVE = PromptVersionDto("chat/note", "sha256:a", "지시", PromptOrigin.YML, NOW)
CANDIDATE = PromptVersionDto("chat/note", "sha256:b", "후보", PromptOrigin.LAB, NOW)


class _Prompts:
    async def load_catalog(self) -> PromptCatalogDto:
        return PromptCatalogDto(
            {"chat/note": ACTIVE},
            [ACTIVE, CANDIDATE],
            [PromptActivationDto("chat/note", "sha256:a", "c" * 40, NOW)],
        )

    async def register_candidate(self, name: str, text: str) -> tuple[PromptVersionDto, bool]:
        return CANDIDATE, False


async def _call(method: str, *, lab_routes: bool, **kwargs: Any) -> Any:
    app = app_with(prompts=_Prompts(), lab_routes=lab_routes)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, "/internal/v1/prompts", **kwargs)


async def test_조회는_이름마다_활성_본문과_이력을_준다() -> None:
    body = (await _call("GET", lab_routes=False)).json()
    assert body["prompts"][0] == {
        "name": "chat/note",
        "activeVersion": "sha256:a",
        "activeText": "지시",
        "versions": [
            {"version": "sha256:a", "origin": "yml", "registeredAt": "2026-10-15T00:00:00Z"},
            {"version": "sha256:b", "origin": "lab", "registeredAt": "2026-10-15T00:00:00Z"},
        ],
        "activations": [
            {
                "version": "sha256:a",
                "deployCommit": "c" * 40,
                "activatedAt": "2026-10-15T00:00:00Z",
            }
        ],
    }


async def test_스위치가_꺼져_있으면_후보_등록_경로가_없다() -> None:
    response = await _call("POST", lab_routes=False, json={"name": "chat/note", "text": "후보"})
    assert response.status_code == 405


async def test_lab_에서는_후보를_등록한다() -> None:
    response = await _call("POST", lab_routes=True, json={"name": "chat/note", "text": "후보"})
    assert response.json() == {"name": "chat/note", "version": "sha256:b", "created": False}


async def test_빈_본문은_거절한다() -> None:
    response = await _call("POST", lab_routes=True, json={"name": "chat/note", "text": ""})
    assert response.status_code == 400


async def test_활성화된_적_없는_이름은_활성_칸이_비어_있다() -> None:
    class _NeverActivated(_Prompts):
        async def load_catalog(self) -> PromptCatalogDto:
            return PromptCatalogDto({}, [CANDIDATE], [])

    app = app_with(prompts=_NeverActivated())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        body = (await client.get("/internal/v1/prompts")).json()
    assert (body["prompts"][0]["activeVersion"], body["prompts"][0]["activeText"]) == (None, None)

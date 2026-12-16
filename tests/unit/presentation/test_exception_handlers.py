"""매핑표에 없는 예외도 계약의 오류 모양으로 나갑니다. Starlette 기본 500 평문이 아닙니다."""

import logging
from typing import Any

import httpx
from fastapi import FastAPI

from heymoa.presentation.exception_handlers import install

URL = "/boom"


def _app() -> FastAPI:
    app = FastAPI()
    install(app)

    @app.get(URL)
    async def boom() -> None:
        raise RuntimeError("secret-token")

    return app


async def _get() -> httpx.Response:
    transport = httpx.ASGITransport(app=_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(URL)


async def test_처리기_없는_예외는_계약_모양의_500입니다() -> None:
    response = await _get()

    assert (response.status_code, response.json()["code"]) == (500, "INTERNAL")


async def test_처리기_없는_예외의_응답에_원래_메시지가_없습니다() -> None:
    response = await _get()

    assert "secret-token" not in response.text


async def test_처리기_없는_예외는_위치를_ERROR_로_남깁니다(caplog: Any) -> None:
    with caplog.at_level(logging.ERROR, logger="heymoa.presentation.exception_handlers"):
        await _get()

    [line] = [
        r.getMessage() for r in caplog.records if r.name == "heymoa.presentation.exception_handlers"
    ]
    assert ("where=" in line, "secret-token" in line) == (True, False)


async def test_처리한_예외를_서버로_다시_올리지_않습니다() -> None:
    """다시 올리면 uvicorn 이 메시지와 스택을 한 번 더 찍습니다."""
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=True)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(URL)

    assert response.status_code == 500


def test_한_경로의_모든_메서드에서_기본_422를_뺍니다() -> None:
    """마지막 메서드만 보면 같은 경로의 다른 메서드 문서에 쓰지 않는 422 가 남습니다."""
    app = FastAPI()

    @app.get("/items/{item_id}")
    async def read(item_id: int) -> None: ...

    @app.put("/items/{item_id}")
    async def write(item_id: int) -> None: ...

    install(app)
    operations = app.openapi()["paths"]["/items/{item_id}"].values()

    assert [op["responses"].get("422") for op in operations] == [None, None]

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from heymoa.presentation.app import Stage, create_app
from heymoa.presentation.dependencies import STATE_KEY


def _recording(name: str, order: list[str]) -> Stage:
    @asynccontextmanager
    async def stage() -> AsyncGenerator[None]:
        order.append(f"open {name}")
        try:
            yield
        finally:
            order.append(f"close {name}")

    return stage


async def test_단계를_순서대로_열고_역순으로_닫습니다() -> None:
    order: list[str] = []
    app = create_app(
        (_recording("connections", order), _recording("workers", order)),
        lambda: object(),  # type: ignore[arg-type, return-value]
    )

    async with app.router.lifespan_context(app):
        order.append("serve")

    assert order == [
        "open connections",
        "open workers",
        "serve",
        "close workers",
        "close connections",
    ]


async def test_단계를_다_연_뒤에_서비스를_꺼냅니다() -> None:
    opened: list[str] = []
    services: Any = object()

    def take() -> Any:
        assert opened == ["connections"], "서비스는 단계를 다 연 뒤에 꺼냅니다"
        return services

    @asynccontextmanager
    async def connections() -> AsyncGenerator[None]:
        opened.append("connections")
        yield

    app = create_app((connections,), take)

    async with app.router.lifespan_context(app):
        assert getattr(app.state, STATE_KEY) is services


async def test_중간_단계가_실패하면_앞서_연_단계만_닫고_뒤_단계는_열지_않습니다() -> None:
    """연결을 연 채 기동이 실패하면 풀과 소켓이 프로세스 끝까지 남습니다."""
    order: list[str] = []

    @asynccontextmanager
    async def checks() -> AsyncGenerator[None]:
        raise RuntimeError("게이트웨이와 설정이 어긋남")
        yield

    app = create_app(
        (_recording("connections", order), checks, _recording("workers", order)),
        lambda: object(),  # type: ignore[arg-type, return-value]
    )

    with pytest.raises(RuntimeError):
        async with app.router.lifespan_context(app):
            pass

    assert order == ["open connections", "close connections"]

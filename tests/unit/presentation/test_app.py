from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from heymoa.presentation.app import Stage, create_app
from heymoa.presentation.dependencies import STATE_KEY


def _recording(name: str, order: list[str]) -> Stage:
    @asynccontextmanager
    async def stage() -> AsyncGenerator[None]:
        order.append(f"open {name}")
        yield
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

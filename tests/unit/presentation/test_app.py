from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from heymoa.presentation.app import create_app
from heymoa.presentation.services import Services


async def test_꺼질_때_큐_받기를_먼저_멈추고_도는_턴을_기다립니다() -> None:
    """턴 드레인에는 상한이 없습니다. 그동안 새 분석을 받으면 꺼지는 태스크가 쥐고 있게 됩니다."""
    order: list[str] = []

    class Turns:
        async def drain(self) -> None:
            order.append("drain")

        @asynccontextmanager
        async def watching(self) -> AsyncIterator[None]:
            yield
            order.append("unwatch")

    unused: Any = None
    services = Services(
        chat=unused,
        turns=Turns(),  # type: ignore[arg-type]
        prompts=unused,
        titles=unused,
        internal_search=unused,
        stop_intake=lambda: order.append("stop_intake"),
    )

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        yield services
        order.append("close")

    app = create_app(open_services)
    async with app.router.lifespan_context(app):
        assert order == []

    # 드레인 중에도 사용자 중지가 닿도록 취소 감시는 드레인 뒤에 거둡니다.
    assert order == ["stop_intake", "drain", "unwatch", "close"]

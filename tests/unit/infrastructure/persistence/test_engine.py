"""일반 DB 풀의 연결 설정입니다. URL 방언은 SQLAlchemy와 psycopg가 나눠 씁니다."""

from typing import Any

import pytest
from sqlalchemy import event

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import create_engine, psycopg_url
from heymoa.infrastructure.policies.loading import load_policies

URL = "postgresql+psycopg://u:p@localhost:1/db"
BUDGET = load_policies().database


class _CapturedError(Exception):
    """드라이버에 닿기 전에 멈추려고 던집니다."""


async def _connect_params() -> dict[str, Any]:
    """실제로 붙기 직전에 드라이버로 넘기는 인자를 잡고 멈춥니다."""
    engine = create_engine(URL, DatabaseSettings(), BUDGET)
    captured: dict[str, Any] = {}

    def grab(_dialect: object, _record: object, _args: object, params: dict[str, Any]) -> None:
        captured.update(params)
        raise _CapturedError

    event.listen(engine.sync_engine, "do_connect", grab)
    with pytest.raises(_CapturedError):
        await engine.connect()
    await engine.dispose()
    return captured


def test_checkpointer가_읽을_수_있게_방언을_뗀다() -> None:
    """psycopg는 SQLAlchemy 방언을 못 읽습니다 — `missing "=" after …`로 죽습니다."""
    assert psycopg_url("postgresql+psycopg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_방언이_없으면_그대로_둔다() -> None:
    assert psycopg_url("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_풀의_최대_연결은_쉬는_연결과_넘침의_합입니다() -> None:
    engine = create_engine(URL, DatabaseSettings(), BUDGET)
    pool: Any = engine.pool

    assert pool.size() + pool._max_overflow == BUDGET.engine_connections  # noqa: SLF001


async def test_일반_풀도_checkpoint_와_같은_keepalive를_씁니다() -> None:
    params = await _connect_params()

    assert (
        params["keepalives"],
        params["keepalives_idle"],
        params["keepalives_interval"],
        params["keepalives_count"],
        params["tcp_user_timeout"],
    ) == (1, 30, 10, 3, 10_000)

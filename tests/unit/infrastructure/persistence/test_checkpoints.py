"""checkpoint 풀이 죽은 커넥션을 걸러내도록 설정돼 있는지 봅니다.

프로덕션에서 채팅이 통째로 멈춘 적이 있습니다. 중간 장비가 유휴 커넥션을 조용히 버려서
앱만 `ESTAB`으로 알고 있었고, 그 소켓에 checkpoint를 쓰다가 TCP 재전송이 끝나는
약 16분 동안 매달렸습니다. Langfuse trace에 952초짜리 턴으로 남았습니다.

세 설정이 겹쳐야 막힙니다. 하나라도 빠지면 그 사고가 그대로 재현되므로 값까지 못박습니다.
"""

from enum import StrEnum
from typing import Any

from langgraph.checkpoint.serde.event_hooks import register_serde_event_listener
from psycopg_pool import AsyncConnectionPool

from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
)
from heymoa.infrastructure.policies.loading import load_policies

URL = "postgresql+psycopg://u:p@localhost/db"


def _pool() -> AsyncConnectionPool[Any]:
    return create_checkpoint_pool(URL, DatabaseSettings(), load_policies().database)


def _kwargs() -> dict[str, Any]:
    kwargs = _pool().kwargs
    assert isinstance(kwargs, dict), "커넥션 kwargs를 dict로 넘깁니다"
    return kwargs


def test_커넥션을_꺼내주기_전에_확인한다() -> None:
    """`check`가 없으면 죽은 커넥션이 사용자 요청에 그대로 물립니다."""
    assert _pool()._check is AsyncConnectionPool.check_connection  # noqa: SLF001 — psycopg가 공개면을 안 줍니다


def test_keepalive로_유휴_커넥션의_죽음을_알아낸다() -> None:
    """유휴 흐름을 30초마다 두드려서 중간 장비가 버리지 못하게 합니다."""
    kwargs = _kwargs()

    assert (
        kwargs["keepalives"],
        kwargs["keepalives_idle"],
        kwargs["keepalives_interval"],
        kwargs["keepalives_count"],
    ) == (1, 30, 10, 3)


def test_보낸_데이터가_ACK를_못_받을_때의_상한이_있다() -> None:
    """이 값이 없으면 `check`의 `SELECT 1`도 같이 매달려서 확인이 무용지물입니다."""
    assert 0 < _kwargs()["tcp_user_timeout"] <= 30_000, "십수 분씩 매달리지 않도록 짧게 둡니다"


def test_쿼리_하나에_정책의_상한을_건다() -> None:
    """상한이 없으면 매달린 쿼리 하나가 풀 연결을 쥔 채 다른 채팅을 세웁니다."""
    seconds = load_policies().database.checkpoint_statement_timeout_seconds

    assert _kwargs()["options"] == f"-c statement_timeout={round(seconds * 1000)}"


def test_LangGraph가_요구하는_kwargs를_그대로_유지한다() -> None:
    """`from_conn_string`이 쓰는 값들입니다. 빠지면 checkpointer가 깨집니다."""
    kwargs = _kwargs()

    assert (
        kwargs["autocommit"],
        kwargs["prepare_threshold"],
        kwargs["row_factory"] is not None,
    ) == (
        True,
        0,
        True,
    )


def test_기동을_막지_않고_만든다() -> None:
    """`open=False`가 아니면 생성자가 커넥션을 열어서, DB가 늦게 뜨는 환경에서 기동이 깨집니다."""
    assert _pool().closed


def test_크기와_수명이_checkpoint_몫에서_온다() -> None:
    budget = load_policies().database
    pool = _pool()

    assert (pool.max_size, pool.max_lifetime) == (
        budget.checkpoint_share,
        budget.max_lifetime_seconds,
    )


async def _round_trip(value: object) -> tuple[object, list[str]]:
    """checkpointer 의 직렬화기로 한 번 쓰고 읽어, 되읽은 값과 그동안 난 허용 목록 사건을 줍니다."""
    kinds: list[str] = []
    unregister = register_serde_event_listener(lambda event: kinds.append(event["kind"]))
    try:
        serde = create_checkpointer(_pool()).serde
        return serde.loads_typed(serde.dumps_typed(value)), kinds
    finally:
        unregister()


async def test_승인_결정을_허용_목록_경고_없이_되읽는다() -> None:
    """허용 목록에 없으면 되읽을 때마다 운영 로그에 경고가 한 줄씩 납니다."""
    _, kinds = await _round_trip({"call-1": ApprovalDecision.APPROVED})

    assert kinds == []


class _Unlisted(StrEnum):
    VALUE = "VALUE"


async def test_승인_결정을_enum_으로_되읽는다() -> None:
    restored, _ = await _round_trip({"call-1": ApprovalDecision.REJECTED})

    assert type(restored["call-1"]) is ApprovalDecision  # type: ignore[index]


async def test_허용_목록에_없는_타입은_엄격_모드처럼_막는다() -> None:
    """환경 변수 `LANGGRAPH_STRICT_MSGPACK` 와 LangGraph 기본값이 바뀌어도 같은 동작이 되게 합니다."""
    restored, _ = await _round_trip({"x": _Unlisted.VALUE})

    assert type(restored["x"]) is str  # type: ignore[index]

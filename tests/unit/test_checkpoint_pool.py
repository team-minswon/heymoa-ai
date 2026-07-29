"""checkpoint 풀이 죽은 커넥션을 걸러내도록 설정돼 있는지 봅니다.

프로덕션에서 채팅이 통째로 멈춘 적이 있습니다. 중간 장비가 유휴 커넥션을 조용히 버려서
앱만 `ESTAB`으로 알고 있었고, 그 소켓에 checkpoint를 쓰다가 TCP 재전송이 끝나는
약 16분 동안 매달렸습니다. Langfuse trace에 952초짜리 턴으로 남았습니다.

세 설정이 겹쳐야 막힙니다. 하나라도 빠지면 그 사고가 그대로 재현되므로 값까지 못박습니다.
"""

from typing import Any

from psycopg_pool import AsyncConnectionPool

from heymoa_ai.platform.bootstrap.di import build_checkpoint_pool
from heymoa_ai.platform.config.settings import DatabaseSettings


def _pool() -> AsyncConnectionPool[Any]:
    return build_checkpoint_pool(DatabaseSettings(url="postgresql+psycopg://u:p@localhost/db"))


def _kwargs() -> dict[str, Any]:
    kwargs = _pool().kwargs
    assert isinstance(kwargs, dict), "커넥션 kwargs를 dict로 넘깁니다"
    return kwargs


def test_커넥션을_꺼내주기_전에_확인한다() -> None:
    """`check`가 없으면 죽은 커넥션이 사용자 요청에 그대로 물립니다."""
    assert _pool()._check is AsyncConnectionPool.check_connection


def test_keepalive로_유휴_커넥션의_죽음을_알아낸다() -> None:
    """유휴 흐름을 30초마다 두드려서 중간 장비가 버리지 못하게 합니다."""
    kwargs = _kwargs()
    assert kwargs["keepalives"] == 1
    assert kwargs["keepalives_idle"] == 30
    assert kwargs["keepalives_interval"] == 10
    assert kwargs["keepalives_count"] == 3


def test_보낸_데이터가_ACK를_못_받을_때의_상한이_있다() -> None:
    """이 값이 없으면 `check`의 `SELECT 1`도 같이 매달려서 확인이 무용지물입니다."""
    timeout = _kwargs()["tcp_user_timeout"]
    assert 0 < timeout <= 30_000, "십수 분씩 매달리지 않도록 짧게 둡니다"


def test_LangGraph가_요구하는_kwargs를_그대로_유지한다() -> None:
    """`from_conn_string`이 쓰는 값들입니다. 빠지면 checkpointer가 깨집니다."""
    kwargs = _kwargs()
    assert kwargs["autocommit"] is True
    assert kwargs["prepare_threshold"] == 0
    assert kwargs["row_factory"] is not None

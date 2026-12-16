"""턴 스트림 Valkey 클라이언트가 매달리지 않는가.

응답이 안 오는 소켓에 상한이 없으면 프레임 하나를 쓰는 턴이 그 자리에서 멈춥니다.
"""

from typing import Any

from heymoa.infrastructure.config.settings import StreamSettings
from heymoa.infrastructure.persistence.valkey.client import create_valkey


def _connection_kwargs() -> dict[str, Any]:
    return dict(create_valkey(StreamSettings()).connection_pool.connection_kwargs)


def test_응답과_연결에_상한을_두고_유휴_연결을_확인한다() -> None:
    kwargs = _connection_kwargs()

    assert (
        kwargs["socket_timeout"],
        kwargs["socket_connect_timeout"],
        kwargs["health_check_interval"],
    ) == (5.0, 5.0, 30)

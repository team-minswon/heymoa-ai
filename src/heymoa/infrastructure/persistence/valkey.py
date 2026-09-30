"""Valkey 연결. 턴 스트림과 대화 잠금이 같이 씁니다."""

import redis.asyncio as valkey

from heymoa.infrastructure.config.settings import StreamSettings

__all__ = ["create_valkey"]

_MAX_CONNECTIONS = 50
"""명령 하나가 1ms 안쪽이라 50 이면 초당 수만 번입니다. 넘치는 순간은 기다립니다."""


def create_valkey(
    settings: StreamSettings, *, max_connections: int = _MAX_CONNECTIONS
) -> valkey.Redis:
    """붙어 보지 않습니다. Valkey 가 죽어도 앱은 떠 있어야 하고, 실패는 첫 `XADD` 가 냅니다.

    **연결이 다 나가 있으면 기다립니다.** redis-py 기본 풀은 바로 던져서, 몰림 시험(동시 100턴)에서
    조각 쓰기 · 중지 감시 · 잠금이 겹친 순간 흐르던 턴이 죽었습니다. 기다림의 상한은 명령 상한과 같습니다.
    """
    pool = valkey.BlockingConnectionPool.from_url(
        settings.url,
        password=settings.password.get_secret_value() or None,
        decode_responses=True,
        socket_timeout=settings.socket_timeout_seconds,
        socket_connect_timeout=settings.connect_timeout_seconds,
        health_check_interval=settings.health_check_seconds,
        max_connections=max_connections,
        timeout=settings.socket_timeout_seconds,
    )
    return valkey.Redis(connection_pool=pool)

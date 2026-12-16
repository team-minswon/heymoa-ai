"""Valkey 연결을 만듭니다."""

import redis.asyncio as valkey

from heymoa.infrastructure.config.settings import StreamSettings

__all__ = ["create_valkey"]

_MAX_CONNECTIONS = 50
"""풀의 최대 연결 수입니다."""


def create_valkey(
    settings: StreamSettings, *, max_connections: int = _MAX_CONNECTIONS
) -> valkey.Redis:
    """Valkey 클라이언트를 만듭니다. 연결을 미리 열지 않고, 연결이 다 나가 있으면 명령 상한까지 기다립니다."""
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

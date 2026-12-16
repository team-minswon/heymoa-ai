"""SQLAlchemy 동기 엔진을 만듭니다."""

from sqlalchemy import Engine
from sqlalchemy import create_engine as create_sqlalchemy_engine

__all__ = ["APPLICATION_NAME", "POOL_RECYCLE_SECONDS", "create_engine"]

APPLICATION_NAME = "heymoa-ai"
"""`pg_stat_activity` 에 남는 이름입니다."""

POOL_RECYCLE_SECONDS = 1800
"""연결을 새로 여는 주기입니다. server Hikari 기본 `maxLifetime`(30분)과 같습니다."""

_DEAD_SOCKET = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 10_000,
}


def create_engine(url: str, *, echo: bool = False) -> Engine:
    """동기 엔진을 만듭니다. 연결은 바로 열지 않습니다."""
    return create_sqlalchemy_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        pool_recycle=POOL_RECYCLE_SECONDS,
        hide_parameters=True,
        connect_args={"application_name": APPLICATION_NAME, **_DEAD_SOCKET},
    )

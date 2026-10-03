"""SQLAlchemy 동기 엔진 하나. 서비스 · 마이그레이션 · 운영 스크립트가 이 함수로 만듭니다.

여기 사는 것은 파생 데이터뿐입니다: pgvector 임베딩, 분석 보관분, LangGraph checkpoint.
원본(note·user·workspace)은 server 소유라 API로만 들어옵니다.

풀 크기 · 상한은 SQLAlchemy · Postgres 기본값을 씁니다. 거는 것은 `pool_pre_ping` 하나입니다 —
없으면 RDS 장애 조치 뒤 죽은 연결을 그대로 씁니다.
"""

from sqlalchemy import Engine
from sqlalchemy import create_engine as create_sqlalchemy_engine

__all__ = ["APPLICATION_NAME", "create_engine"]

APPLICATION_NAME = "heymoa-ai"
"""`pg_stat_activity` 에 남는 이름입니다. 트랜잭션마다 `heymoa-ai:<목적>` 으로 덮어 목적이 보입니다."""


def create_engine(url: str, *, echo: bool = False) -> Engine:
    """연결을 바로 열지 않습니다. 기동이 DB 상태에 묶이지 않습니다."""
    return create_sqlalchemy_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        connect_args={"application_name": APPLICATION_NAME},
    )

"""SQLAlchemy 동기 엔진 하나. 서비스 · 마이그레이션 · 운영 스크립트가 이 함수로 만듭니다.

여기 사는 것은 파생 데이터뿐입니다: pgvector 임베딩, 분석 보관분, LangGraph checkpoint.
원본(note·user·workspace)은 server 소유라 API로만 들어옵니다.

풀 크기 · 쿼리 상한은 SQLAlchemy · Postgres 기본값을 씁니다. 거는 것은 사고가 필요를 보인 둘입니다.

- `pool_pre_ping` — RDS 장애 조치 뒤 죽은 연결을 그대로 쓰지 않습니다
- `_DEAD_SOCKET` — 중간 장비가 유휴 연결을 조용히 버리면 앱은 연결이 살아 있다고 알고, 그 소켓에 쓴
  쿼리(빌릴 때의 ping 도)가 TCP 재전송이 끝날 때까지 약 16분 매달립니다. 운영에서 952초짜리 채팅 턴으로
  남았습니다(APP-250). keepalive 가 유휴 소켓을, `tcp_user_timeout` 이 보낸 데이터의 무응답을 끊습니다
"""

from sqlalchemy import Engine
from sqlalchemy import create_engine as create_sqlalchemy_engine

__all__ = ["APPLICATION_NAME", "create_engine"]

APPLICATION_NAME = "heymoa-ai"
"""`pg_stat_activity` 에 남는 이름입니다. 트랜잭션마다 `heymoa-ai:<목적>` 으로 덮어 목적이 보입니다."""

_DEAD_SOCKET = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 10_000,
}


def create_engine(url: str, *, echo: bool = False) -> Engine:
    """연결을 바로 열지 않습니다. 기동이 DB 상태에 묶이지 않습니다."""
    return create_sqlalchemy_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        # 오류 문자열에서 바인드 값을 뺍니다. 값에는 질의와 전사 본문이 실려 로그 · 추적으로 샙니다.
        hide_parameters=True,
        connect_args={"application_name": APPLICATION_NAME, **_DEAD_SOCKET},
    )

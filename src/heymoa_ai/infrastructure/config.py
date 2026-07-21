"""환경변수 설정.

pydantic-settings를 쓰지 않는다 — 지금 필요한 값이 하나뿐이라 의존성값을 못 한다.
값이 대여섯 개로 늘면 그때 바꾼다.
"""

import os
from dataclasses import dataclass

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"


@dataclass(frozen=True)
class Settings:
    database_url: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(database_url=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))

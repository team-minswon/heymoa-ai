"""시험용 DB 관문. 운영과 같은 동기 엔진 · 같은 경계를 쓰고 관측만 버립니다."""

from typing import Any

from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.gateway import Database

__all__ = ["database_for"]


class _Silent:
    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, *_: Any) -> None: ...

    def report_error(self, *_: Any) -> None: ...


def database_for(url: str) -> Database:
    return Database(create_engine(url), _Silent())

"""SQLSTATE 계열마다 우리 저장 오류로 바뀌는지, 버그는 그대로 두는지."""

import pytest
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from heymoa.application.interfaces.storage import (
    StorageConflictError,
    StorageRejectedError,
    StorageTimeoutError,
    StorageUnavailableError,
)
from heymoa.infrastructure.persistence.database.errors import translate


class _DriverError(Exception):
    def __init__(self, sqlstate: str | None) -> None:
        super().__init__("driver")
        self.sqlstate = sqlstate


def _error(kind: type[DBAPIError], sqlstate: str | None) -> DBAPIError:
    return kind("SELECT 1", {}, _DriverError(sqlstate))


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_error(DBAPIError, "57014"), StorageTimeoutError),
        (_error(DBAPIError, "55P03"), StorageTimeoutError),
        (_error(IntegrityError, "23505"), StorageConflictError),
        (_error(DBAPIError, "40001"), StorageConflictError),
        (_error(DBAPIError, "40P01"), StorageConflictError),
        (_error(OperationalError, "08006"), StorageUnavailableError),
        (_error(OperationalError, "57P01"), StorageUnavailableError),
        (_error(OperationalError, None), StorageUnavailableError),
        (_error(DBAPIError, "22001"), StorageRejectedError),
        (PoolTimeoutError(), StorageUnavailableError),
    ],
)
def test_SQLSTATE_계열마다_우리_오류로_바뀝니다(error: Exception, expected: type) -> None:
    assert type(translate(error)) is expected  # type: ignore[arg-type]


@pytest.mark.parametrize("sqlstate", ["42601", "42703", "25006"])
def test_우리_코드의_버그는_번역하지_않습니다(sqlstate: str) -> None:
    assert translate(_error(ProgrammingError, sqlstate)) is None

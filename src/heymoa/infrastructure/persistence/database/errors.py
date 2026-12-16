"""DB 오류를 우리 저장 오류로 바꾸는 표입니다."""

from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from heymoa.application.interfaces.storage import (
    StorageConflictError,
    StorageError,
    StorageRejectedError,
    StorageTimeoutError,
    StorageUnavailableError,
)

__all__ = ["SERIALIZATION_FAILURE", "sqlstate", "translate"]

SERIALIZATION_FAILURE = "40001"

_TIMEOUT = frozenset({"57014", "55P03"})
"""쿼리 상한(`query_canceled`)과 잠금 대기 상한(`lock_not_available`)입니다."""

_CONFLICT = frozenset({"23505", SERIALIZATION_FAILURE, "40P01"})
"""유일성 위반 · 직렬화 실패 · 교착입니다."""

_REJECTED_CLASS = "22"
"""데이터 예외 계열입니다. 칸에 안 들어가는 길이 · 형식처럼 들어온 값이 어긋난 경우입니다."""

_UNAVAILABLE_CLASSES = ("08", "57P")
"""연결 예외 계열과 서버 종료 · 재시작 계열입니다."""


def sqlstate(error: BaseException) -> str | None:
    """DBAPI 오류의 SQLSTATE 를 읽습니다.

    Returns:
        드라이버 밖에서 난 오류면 None 입니다.
    """
    original = getattr(error, "orig", None)
    return getattr(original, "sqlstate", None)


def translate(error: SQLAlchemyError) -> StorageError | None:
    """DB 오류를 우리 저장 오류로 바꿉니다.

    Returns:
        바꾼 오류입니다. 문법 · 없는 칸 · 읽기 전용 위반 같은 우리 코드의 버그면 None 입니다.
    """
    if isinstance(error, PoolTimeoutError):
        return StorageUnavailableError("연결 풀에서 연결을 받지 못했습니다")
    code = sqlstate(error)
    if code in _TIMEOUT:
        return StorageTimeoutError(f"상한을 넘었습니다 (SQLSTATE {code})")
    if code in _CONFLICT:
        return StorageConflictError(f"다른 쓰기와 겹쳤습니다 (SQLSTATE {code})")
    if code is not None and code.startswith(_REJECTED_CLASS):
        return StorageRejectedError(f"DB 가 값을 받지 않았습니다 (SQLSTATE {code})")
    if code is not None and code.startswith(_UNAVAILABLE_CLASSES):
        return StorageUnavailableError(f"DB 에 닿지 못했습니다 (SQLSTATE {code})")
    if code is None and isinstance(error, (OperationalError, InterfaceError)):
        return StorageUnavailableError("DB 에 닿지 못했습니다")
    if isinstance(error, DBAPIError) and error.connection_invalidated:
        return StorageUnavailableError("DB 연결이 끊겼습니다")
    return None

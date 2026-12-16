"""DB 저장소가 올리는 실패입니다. 원문 메시지는 싣지 않습니다."""

__all__ = [
    "StorageConflictError",
    "StorageError",
    "StorageRejectedError",
    "StorageTimeoutError",
    "StorageUnavailableError",
]


class StorageError(Exception):
    """저장소가 일을 끝내지 못했습니다."""


class StorageUnavailableError(StorageError):
    """DB 에 닿지 못했습니다. 잠시 뒤 다시 하면 될 수 있습니다."""


class StorageTimeoutError(StorageError):
    """쿼리나 잠금 대기가 상한을 넘었습니다."""


class StorageConflictError(StorageError):
    """다른 쓰기와 겹쳐 실패했습니다. 유일성 위반·직렬화 실패·교착입니다."""


class StorageRejectedError(StorageError):
    """DB 가 값을 받지 않았습니다. 칸에 안 들어가는 길이나 형식처럼 입력이 어긋난 경우입니다."""

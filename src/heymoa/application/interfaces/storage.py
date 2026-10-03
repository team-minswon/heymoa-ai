"""DB 저장소가 낼 수 있는 실패입니다. 저장소를 쓰는 port 가 클래스 설명에서 약속하고, 트랜잭션 경계가 DB 오류를 이 말로 바꿉니다.

원문 메시지는 싣지 않습니다. 쿼리 값과 전사 본문이 로그에 섞입니다.
"""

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
    """다른 쓰기와 겹쳐 졌습니다. 유일성 위반 · 직렬화 실패 · 교착입니다."""


class StorageRejectedError(StorageError):
    """DB 가 값을 받지 않았습니다. 칸에 안 들어가는 길이 · 형식처럼 입력이 어긋난 것입니다."""

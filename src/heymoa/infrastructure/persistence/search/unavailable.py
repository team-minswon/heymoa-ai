"""검색이 "못 찾았다"로 답할 실패입니다. 나머지(우리 코드의 버그)는 도구 경계까지 올라가 로그에 남습니다."""

from collections.abc import Awaitable, Callable, Iterable

from heymoa.application.interfaces.storage import StorageError
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import ErrorMap
from heymoa.infrastructure.llm.failures import PROVIDER_FAILURES

__all__ = ["UNAVAILABLE", "surviving"]

UNAVAILABLE: ErrorMap = {(StorageError, *PROVIDER_FAILURES): SearchUnavailableError}
"""DB 가 답하지 않거나 임베딩 게이트웨이가 답하지 않았습니다. 다음 질의가 그대로 다시 하면 됩니다."""


async def surviving[T](reads: Iterable[Callable[[], Awaitable[T]]]) -> list[T]:
    """검색 축을 순서대로 읽고 일시 실패한 축만 제외합니다. 취소와 코드 오류는 전파합니다."""
    found: list[T] = []
    for read in reads:
        try:
            found.append(await read())
        except SearchUnavailableError:
            continue
    return found

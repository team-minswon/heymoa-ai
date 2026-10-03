"""검색이 "못 찾았다"로 답할 실패입니다. 나머지(우리 코드의 버그)는 도구 경계까지 올라가 로그에 남습니다."""

from collections.abc import Sequence

from heymoa.application.interfaces.storage import StorageError
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import ErrorMap
from heymoa.infrastructure.llm.failures import PROVIDER_FAILURES

__all__ = ["UNAVAILABLE", "surviving"]

UNAVAILABLE: ErrorMap = {(StorageError, *PROVIDER_FAILURES): SearchUnavailableError}
"""DB 가 답하지 않거나 임베딩 게이트웨이가 답하지 않았습니다. 다음 질의가 그대로 다시 하면 됩니다."""


def surviving[T](settled: Sequence[T | BaseException]) -> list[T]:
    """`gather(return_exceptions=True)` 의 결과에서 답한 축만 남깁니다. 한 축이 못 찾은 것은 넘기고,
    그 밖의 예외(우리 코드의 버그)는 다시 올립니다. 삼키면 버그가 한 축의 일시 실패처럼 보입니다."""
    for result in settled:
        if isinstance(result, BaseException) and not isinstance(result, SearchUnavailableError):
            raise result
    return [result for result in settled if not isinstance(result, BaseException)]

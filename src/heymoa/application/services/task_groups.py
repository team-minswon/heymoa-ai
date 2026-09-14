"""task group 이 묶어 올린 예외를 다루는 규칙입니다(`harness/current/rules/concurrency.md`)."""

__all__ = ["unwrap_error"]


def unwrap_error(error: BaseExceptionGroup[BaseException]) -> BaseException:
    """task group 이 감싼 것을 원래 모양으로 되돌립니다.

    작업 단위 격리를 지나가는 것은 취소와 프로세스를 죽이는 실패뿐입니다(`Exception` 이
    아닌 것). 부르는 쪽은 그것을 그대로 봐야 합니다 — 묶음으로 오면 `CancelledError`
    인지 판정하는 자리가 전부 어긋납니다.
    """
    if len(error.exceptions) == 1:
        return error.exceptions[0]
    return error

"""task group 이 묶어 올린 예외를 다루는 규칙을 담습니다."""

__all__ = ["unwrap_error"]


def unwrap_error(error: BaseExceptionGroup[BaseException]) -> BaseException:
    """task group 이 감싼 예외가 하나뿐이면 그 예외를, 아니면 묶음을 그대로 돌려줍니다."""
    if len(error.exceptions) == 1:
        return error.exceptions[0]
    return error

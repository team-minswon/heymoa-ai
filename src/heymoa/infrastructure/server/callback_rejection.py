import logging

import httpx

from heymoa.infrastructure.server.schemas.envelope import error_code

__all__ = ["close_on_final_rejection", "is_retryable_conflict"]

_FINAL_REJECTIONS = frozenset(
    {httpx.codes.BAD_REQUEST, httpx.codes.NOT_FOUND, httpx.codes.CONFLICT}
)
_RETRYABLE_CONFLICT = "CONFLICT"
"""낙관적 락 실패가 내는 범용 409 오류 코드입니다."""


def close_on_final_rejection(
    logger: logging.Logger, response: httpx.Response, label: str, ids: str
) -> bool:
    """다시 보내도 결과가 같은 거절이면 로그를 남깁니다.

    Args:
        logger: 거절을 남길 로거입니다.
        response: callback 응답입니다.
        label: 로그에 적을 callback 이름입니다.
        ids: 로그에 적을 식별자 문자열입니다.

    Returns:
        400·404·409(재시도할 충돌 제외) 거절이면 True 입니다. 404 는 경고, 나머지는 오류로 남깁니다.
    """
    if response.status_code not in _FINAL_REJECTIONS:
        return False
    if is_retryable_conflict(response):
        return False
    log = logger.warning if response.status_code == httpx.codes.NOT_FOUND else logger.error
    log(
        "%s callback 을 server 가 거절했습니다: %s status=%d code=%s",
        label,
        ids,
        response.status_code,
        error_code(response),
    )
    return True


def is_retryable_conflict(response: httpx.Response) -> bool:
    """잠시 뒤 다시 보내면 성공할 수 있는 낙관적 락 실패의 409 인지 봅니다."""
    return (
        response.status_code == httpx.codes.CONFLICT and error_code(response) == _RETRYABLE_CONFLICT
    )

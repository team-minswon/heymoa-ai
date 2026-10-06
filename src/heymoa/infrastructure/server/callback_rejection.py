import logging

import httpx

__all__ = ["close_on_final_rejection", "error_code", "is_retryable_conflict"]

_FINAL_REJECTIONS = frozenset(
    {httpx.codes.BAD_REQUEST, httpx.codes.NOT_FOUND, httpx.codes.CONFLICT}
)
_RETRYABLE_CONFLICT = "CONFLICT"
"""낙관적 락 실패가 내는 범용 409 입니다. 잠시 뒤 다시 보내면 성공할 수 있어 닫지 않습니다."""


def close_on_final_rejection(
    logger: logging.Logger, response: httpx.Response, label: str, ids: str
) -> bool:
    """server 가 같은 요청에 항상 같은 답을 주는 거절이면 로그를 남기고 참입니다.

    결과 검증 실패(400)·그 사이 삭제된 대상(404)·보관한 콜백과의 충돌(409)은 다시 보내도 같아, 재수신으로
    DLQ 까지 가는 것보다 여기서 끝냅니다. 404 는 분석 중 지운 프로젝트에서 정상으로 나므로 경고이고,
    400·409 는 사람이 봐야 해 ERROR 입니다. 401·403·5xx·시간 초과는 재전송이 재시도입니다.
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
    """낙관적 락 실패의 범용 409 인가입니다. 잠시 뒤 다시 보내면 성공할 수 있습니다."""
    return (
        response.status_code == httpx.codes.CONFLICT and error_code(response) == _RETRYABLE_CONFLICT
    )


def error_code(response: httpx.Response) -> str | None:
    """`{"success":false,"error":{"code":...}}` 모양일 때만 읽고, 아니면 None 입니다."""
    try:
        error = response.json()["error"]
        code = error["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) else None

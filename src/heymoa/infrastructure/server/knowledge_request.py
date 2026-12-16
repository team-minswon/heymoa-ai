"""승인 지식 조회 어댑터들이 함께 쓰는 GET·봉투 풀기·페이지 검증을 담습니다."""

import logging
from collections.abc import Sequence

import httpx
from pydantic import BaseModel

from heymoa.application.dto.project_knowledge import (
    KnowledgeEntriesDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.server.read_retry import get_with_retry
from heymoa.infrastructure.server.schemas.envelope import error_code
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import (
    KnowledgePageBody,
    KnowledgeResponseBody,
)

__all__ = [
    "KnowledgeParams",
    "get_knowledge",
    "page_params",
    "read_page",
    "reader_params",
    "require_version",
    "to_knowledge_failure",
]

logger = logging.getLogger(__name__)

type KnowledgeParams = dict[str, str | int | Sequence[str]]


async def get_knowledge[B: BaseModel](
    client: httpx.AsyncClient,
    project_id: Tsid,
    suffix: str,
    params: KnowledgeParams,
    body_type: type[B],
    retry: ServerReadRetryPolicy | None = None,
    resource: str = "knowledge",
) -> B:
    """프로젝트 아래 `/<resource>/<suffix>` 를 읽고 응답 봉투를 풀어 본문을 돌려줍니다.

    Args:
        resource: 승인 사실의 자리입니다. `knowledge` 나 `meeting-records` 입니다.

    Raises:
        KnowledgeReadError: 읽기가 실패하거나 응답이 계약과 다를 때입니다.
    """
    try:
        response = await get_with_retry(
            client,
            f"/internal/v1/projects/{project_id}/{resource}/{suffix}",
            retry,
            params=params,
            follow_redirects=False,
        )
        if response.status_code != 200:
            failure = to_knowledge_failure(response.status_code, _error_code(response))
            raise KnowledgeReadError(failure)
        envelope = KnowledgeResponseBody.model_validate_json(response.content)
        if not envelope.success or envelope.error is not None or envelope.data is None:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
        return body_type.model_validate(envelope.data)
    except KnowledgeReadError:
        raise
    except httpx.RequestError as error:
        raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE) from error
    except ValueError as error:
        logger.warning(
            "승인 지식 응답을 읽지 못했습니다: resource=%s suffix=%s error_type=%s %s",
            resource,
            suffix,
            type(error).__name__,
            failure_where(error),
        )
        raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error


def reader_params(reader: KnowledgeReaderDto, version: int | None) -> KnowledgeParams:
    result: KnowledgeParams = {
        "workspaceId": str(reader.workspace_id),
        "requestedBy": str(reader.requested_by),
    }
    if version is not None:
        result["approvalVersion"] = version
    return result


def page_params(page: KnowledgePageDto | None, limit: str, after: str) -> KnowledgeParams:
    result: KnowledgeParams = {limit: page.limit if page else 0}
    if page is not None and page.after is not None:
        result[after] = str(page.after)
    return result


def require_version(actual: int, expected: int | None) -> None:
    if expected is not None and actual != expected:
        raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)


def read_page[T, B](
    body: KnowledgePageBody[B],
    values: tuple[T, ...],
    ids: tuple[Tsid, ...],
    query: KnowledgePageDto | None,
) -> KnowledgeEntriesDto[T]:
    """페이지의 크기·순서·이어 읽기 위치가 요청과 맞는지 보고 `KnowledgeEntriesDto` 로 옮깁니다.

    Raises:
        ValueError: 페이지가 요청과 맞지 않을 때입니다.
    """
    ordered = tuple(str(x) for x in ids)
    if query is None or len(ids) > query.limit or ordered != tuple(sorted(set(ordered))):
        raise ValueError("페이지의 크기·순서·중복이 올바르지 않습니다")
    if query.after is not None and any(str(x) <= str(query.after) for x in ids):
        raise ValueError("페이지가 이전 위치로 되돌아갔습니다")
    expected = str(ids[-1]) if body.has_more and ids else None
    if (body.has_more and not ids) or body.next_after_id != expected:
        raise ValueError("이어 읽기 위치가 마지막 실제 항목과 다릅니다")
    return KnowledgeEntriesDto(values, body.has_more, parse_tsid(expected) if expected else None)


_WIRE_FAILURES = {
    (409, "PROJECT_KNOWLEDGE_CONFLICT"): KnowledgeReadFailure.CONFLICT,
    (404, "NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
    (404, "WORKSPACE_NOT_FOUND"): KnowledgeReadFailure.ACCESS_DENIED,
    (404, "PROJECT_NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
    (400, "BAD_REQUEST"): KnowledgeReadFailure.INVALID_REQUEST,
}


def to_knowledge_failure(status: int, code: str | None) -> KnowledgeReadFailure:
    """server 실패 응답의 상태와 오류 코드를 `KnowledgeReadFailure` 로 옮깁니다."""
    if status >= 500:
        return KnowledgeReadFailure.UNAVAILABLE
    if status == 401:
        return KnowledgeReadFailure.UNAUTHORIZED
    if status == 403:
        return KnowledgeReadFailure.ACCESS_DENIED
    return _WIRE_FAILURES.get((status, code or ""), KnowledgeReadFailure.INVALID_RESPONSE)


def _error_code(response: httpx.Response) -> str | None:
    """실패 봉투의 오류 코드를 꺼냅니다.

    Returns:
        봉투 모양이 아니면 None 입니다.
    """
    try:
        payload = response.json()
    except ValueError:
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("success") is not False
        or payload.get("data") is not None
    ):
        return None
    return error_code(response)

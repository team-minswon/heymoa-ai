"""승인 지식 조회 어댑터 둘(`project_knowledge`·`knowledge_graph`)이 같이 쓰는 GET·봉투·페이지 검증입니다."""

from collections.abc import Sequence

import httpx
from pydantic import BaseModel

from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.schemas.project_knowledge import (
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
]

type KnowledgeParams = dict[str, str | int | Sequence[str]]


async def get_knowledge[B: BaseModel](
    client: httpx.AsyncClient,
    token: str,
    project_id: Tsid,
    suffix: str,
    params: KnowledgeParams,
    body_type: type[B],
) -> B:
    """`/knowledge/<suffix>` 를 읽어 응답 봉투를 풀어 본문만 돌려주고, 실패는 `KnowledgeReadError` 로 옮깁니다."""
    try:
        response = await client.get(
            f"/internal/v1/projects/{project_id}/knowledge/{suffix}",
            params=params,
            headers={INTERNAL_TOKEN_HEADER: token},
            follow_redirects=False,
        )
        if response.status_code >= 500:
            raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
        if response.status_code in (401, 403):
            raise KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED)
        if response.status_code != 200:
            raise KnowledgeReadError(_failure_code(response))
        envelope = KnowledgeResponseBody.model_validate_json(response.content)
        if not envelope.success or envelope.error is not None or envelope.data is None:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
        return body_type.model_validate(envelope.data)
    except KnowledgeReadError:
        raise
    except httpx.RequestError as error:
        raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE) from error
    except ValueError as error:
        raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error


def reader_params(reader: KnowledgeReader, version: int | None) -> KnowledgeParams:
    result: KnowledgeParams = {
        "workspaceId": str(reader.workspace_id),
        "requestedBy": str(reader.requested_by),
    }
    if version is not None:
        if version < 0:
            raise ValueError("승인 버전은 음수일 수 없습니다")
        result["approvalVersion"] = version
    return result


def page_params(page: KnowledgePage | None, limit: str, after: str) -> KnowledgeParams:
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
    query: KnowledgePage | None,
) -> KnowledgeEntries[T]:
    """페이지의 크기·순서·이어 읽기 위치가 요청과 맞는지 보고 우리 값으로 옮깁니다."""
    ordered = tuple(str(x) for x in ids)
    if query is None or len(ids) > query.limit or ordered != tuple(sorted(set(ordered))):
        raise ValueError("페이지의 크기·순서·중복이 올바르지 않습니다")
    if query.after is not None and any(str(x) <= str(query.after) for x in ids):
        raise ValueError("페이지가 이전 위치로 되돌아갔습니다")
    expected = str(ids[-1]) if body.has_more and ids else None
    if (body.has_more and not ids) or body.next_after_id != expected:
        raise ValueError("이어 읽기 위치가 마지막 실제 항목과 다릅니다")
    return KnowledgeEntries(values, body.has_more, parse_tsid(expected) if expected else None)


def _failure_code(response: httpx.Response) -> KnowledgeReadFailure:
    payload = response.json()
    if (
        not isinstance(payload, dict)
        or payload.get("success") is not False
        or payload.get("data") is not None
    ):
        return KnowledgeReadFailure.INVALID_RESPONSE
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if not isinstance(code, str):
        return KnowledgeReadFailure.INVALID_RESPONSE
    return {
        (409, "PROJECT_KNOWLEDGE_CONFLICT"): KnowledgeReadFailure.CONFLICT,
        (404, "NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
        # 멤버가 아닌 조회 주체에게 서버는 워크스페이스가 없다고 답합니다(존재를 숨김). 짝에서 봤습니다.
        (404, "WORKSPACE_NOT_FOUND"): KnowledgeReadFailure.ACCESS_DENIED,
        (404, "PROJECT_NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
        # 요청 자체가 잘못된 것(빈·중복 frontier, 상한 초과, TSID 아님). 계약 오류와 가릅니다.
        (400, "BAD_REQUEST"): KnowledgeReadFailure.INVALID_REQUEST,
    }.get((response.status_code, code), KnowledgeReadFailure.INVALID_RESPONSE)

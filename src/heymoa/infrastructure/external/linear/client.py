"""Linear GraphQL 을 부르고 응답을 꺼내는 공통 함수를 담습니다."""

from typing import Any

from heymoa.infrastructure.external.http import (
    FailureError,
    Transport,
    as_dict,
    bearer,
    request,
    rows,
)

__all__ = ["API", "LinearError", "child", "execute", "has_more", "nodes"]

API = "https://api.linear.app/graphql"


class LinearError(FailureError):
    """GraphQL `errors` 로 온 실패입니다. HTTP 실패와는 다른 예외입니다."""


async def execute(
    transport: Transport,
    token: str,
    document: str,
    variables: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GraphQL 질의를 한 번 보내고 `data` 를 돌려줍니다.

    Raises:
        LinearError: 응답에 `errors` 가 있을 때입니다.
    """
    payload: dict[str, Any] = {"query": document}
    if variables is not None:
        payload["variables"] = variables
    body = as_dict(
        await request(
            transport, "POST", API, headers={"Authorization": bearer(token)}, json=payload
        )
    )
    errors = body.get("errors")
    if errors:
        detail = "; ".join(_reason(error) for error in errors if isinstance(error, dict))
        raise LinearError("Linear 요청에 실패했습니다.", detail=detail[:400])
    data = body.get("data")
    return {} if data is None else as_dict(data)


def _reason(error: dict[str, Any]) -> str:
    """GraphQL 오류의 `message` 에 `extensions` 의 필드별 사유를 붙여 실패 사유를 만듭니다."""
    message = str(error.get("message", "")) or "알 수 없는 오류"
    extensions = error.get("extensions")
    if not isinstance(extensions, dict):
        return message
    said = extensions.get("userPresentableMessage")
    meta = extensions.get("meta")
    parts = [str(said)] if said else []
    parts += [f"{key}: {value}" for key, value in _fields(meta)]
    return f"{message} ({', '.join(parts)})" if parts else message


def _fields(meta: object) -> list[tuple[str, str]]:
    """`meta` 에 담긴 필드별 사유를 (필드, 사유) 목록으로 폅니다."""
    if not isinstance(meta, dict):
        return []
    return [(str(key), str(value)) for key, value in meta.items()]


def child(container: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    """`{key: {...}}` 의 안쪽 객체를 꺼냅니다.

    Returns:
        값이 `null` 이면 None 입니다.

    Raises:
        FailureError: 값이 객체가 아닐 때입니다.
    """
    inner = as_dict(container).get(key) if container is not None else None
    return None if inner is None else as_dict(inner)


def nodes(container: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    """`{key: {nodes: [...]}}` 의 목록을 꺼냅니다.

    Returns:
        중간이 `null` 이면 빈 목록입니다.
    """
    found = (child(container, key) or {}).get("nodes")
    return [] if found is None else rows(found)


def has_more(container: dict[str, Any] | None, key: str) -> bool:
    """`{key: {pageInfo: {hasNextPage}}}` 를 읽습니다.

    Returns:
        중간이 `null` 이면 False 입니다.
    """
    return bool((child(child(container, key), "pageInfo") or {}).get("hasNextPage"))

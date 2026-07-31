"""Linear GraphQL 호출의 공통 경로.

SDK를 안 씁니다. 엔드포인트 하나에 문서 한 번이면 되고, SDK는 의존과 인증 방식만
늘립니다.
"""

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
    """GraphQL `errors`로 온 실패입니다. HTTP 실패와 갈라야 합니다.

    같은 자리에서 401까지 삼키면 만료된 연동이 "그 이슈가 없다"로 보입니다.
    """


async def execute(
    transport: Transport,
    token: str,
    document: str,
    variables: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GraphQL 한 번. `errors`가 있으면 `LinearError`로 올립니다.

    Linear는 요청 실패를 200과 함께 `{"errors": [...], "data": null}`로 줍니다.
    `data`를 빈 값으로 바꾸면 "팀이 없습니다" 같은 거짓 빈 결과가 나갑니다.
    조회와 쓰기가 같이 쓰는 길이라 문구를 조회로 고정하지 않습니다.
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
        raise LinearError(f"Linear 요청에 실패했습니다: {detail or '알 수 없는 오류'}"[:400])
    data = body.get("data")
    return {} if data is None else as_dict(data)


def _reason(error: dict[str, Any]) -> str:
    """`message`만으로는 무엇을 고쳐야 할지 알 수 없습니다.

    Linear는 입력이 틀리면 `message`에 "Argument Validation Error"만 담고 **어느 필드가
    왜 틀렸는지는 `extensions`에 둡니다.** 그것을 버리면 모델도 사용자도 우리도 원인을
    못 봅니다. 운영에서 이슈 생성이 계속 실패하는데 로그에 그 한 줄뿐이었습니다.
    """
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
    """`meta`가 필드별 사유를 담을 때 그것을 폅니다. 모양은 Linear가 정합니다."""
    if not isinstance(meta, dict):
        return []
    return [(str(key), str(value)) for key, value in meta.items()]


def child(container: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    """`{key: {...}}`의 안쪽 객체입니다. `null`이면 `None`, 객체가 아니면 올립니다.

    `or {}`로 넘기면 안 됩니다. 없는 것과 모양이 틀린 것은 다른 결과여야 합니다.
    """
    inner = as_dict(container).get(key) if container is not None else None
    return None if inner is None else as_dict(inner)


def nodes(container: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    """`{key: {nodes: [...]}}`를 꺼냅니다. 중간이 `null`이어도 빈 목록입니다.

    항목 모양 검증은 `rows`에 맡깁니다. 렌더 자리에서 조용히 거르면 오류 응답이
    빈 결과 성공으로 둔갑합니다.
    """
    found = (child(container, key) or {}).get("nodes")
    return [] if found is None else rows(found)


def has_more(container: dict[str, Any] | None, key: str) -> bool:
    """`{key: {pageInfo: {hasNextPage}}}`입니다. 중간이 `null`이어도 `False`입니다."""
    return bool((child(child(container, key), "pageInfo") or {}).get("hasNextPage"))

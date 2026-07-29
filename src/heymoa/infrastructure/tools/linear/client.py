"""Linear GraphQL 호출의 공통 경로.

SDK를 안 씁니다. 엔드포인트 하나에 문서 한 번이면 되고, SDK는 의존과 인증 방식만
늘립니다. 이 패키지의 도구는 전부 `linear_tool`로 선언합니다. `@tool`을 직접 쓰면
렌더 실패가 경계 밖으로 새서 턴이 통째로 죽습니다.
"""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.infrastructure.agent.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.http import (
    MALFORMED,
    FailureError,
    as_dict,
    bearer,
    request,
    rows,
)
from heymoa.infrastructure.tools.result import ToolResult, failure

__all__ = [
    "API",
    "BUNDLE",
    "CREDENTIAL",
    "LinearError",
    "ToolReturn",
    "child",
    "execute",
    "has_more",
    "linear_tool",
    "nodes",
]

logger = logging.getLogger(__name__)

API = "https://api.linear.app/graphql"
CREDENTIAL = "linear"
BUNDLE = "linear.issues"

type ToolReturn = tuple[str, ToolResult]
type ToolBody = Callable[..., Awaitable[ToolReturn]]


class LinearError(FailureError):
    """GraphQL `errors`로 온 실패입니다. HTTP 실패와 갈라야 합니다.

    같은 자리에서 401까지 삼키면 만료된 연동이 "그 이슈가 없다"로 보입니다.
    """


def linear_tool(name: str) -> Callable[[ToolBody], BaseTool]:
    """요청부터 렌더까지 본문 전체를 한 경계 안에서 돌립니다.

    도구마다 try를 손으로 치면 폭이 제각각이 되어 렌더가 경계 밖에 남습니다.
    잡는 범위는 좁습니다. `FailureError`는 보여줄 문구를 이미 갖고 있고,
    `TypeError`·`AttributeError`·`LookupError`는 응답 모양이 틀릴 때 나는 것들입니다.
    그 밖은 우리 버그라 덮지 않고, 잡은 것도 traceback을 로그로 남깁니다.
    """

    def bind(body: ToolBody) -> BaseTool:
        @functools.wraps(body)
        async def guarded(*args: Any, **kwargs: Any) -> ToolReturn:
            try:
                return await body(*args, **kwargs)
            except FailureError as exc:
                return failure(str(exc))
            except (TypeError, AttributeError, LookupError):
                logger.exception("Linear 응답을 읽지 못했습니다: tool=%s", name)
                return failure(MALFORMED)

        return tool(name, response_format="content_and_artifact")(guarded)

    return bind


async def execute(
    deps: ToolDeps,
    runtime: ToolRuntime[AgentContext],
    document: str,
    variables: dict[str, object] | None = None,
) -> dict[str, Any]:
    """GraphQL 한 번. `errors`가 있으면 `LinearError`로 올립니다.

    Linear는 요청 실패를 200과 함께 `{"errors": [...], "data": null}`로 줍니다.
    `data`를 빈 값으로 바꾸면 "팀이 없습니다" 같은 거짓 빈 결과가 나갑니다.
    조회와 쓰기가 같이 쓰는 길이라 문구를 조회로 고정하지 않습니다.
    """
    payload: dict[str, object] = {"query": document}
    if variables is not None:
        payload["variables"] = variables
    body = as_dict(
        await request(
            deps, "POST", API, headers={"Authorization": bearer(runtime, CREDENTIAL)}, json=payload
        )
    )
    errors = body.get("errors")
    if errors:
        detail = "; ".join(
            str(error.get("message", error)) for error in errors if isinstance(error, dict)
        )
        raise LinearError(f"Linear 요청에 실패했습니다: {detail or '알 수 없는 오류'}"[:200])
    data = body.get("data")
    return {} if data is None else as_dict(data)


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

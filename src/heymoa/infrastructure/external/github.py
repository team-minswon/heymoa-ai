"""GitHub REST 호출. 응답을 그대로 돌려주고 렌더는 `tools/`가 합니다."""

from typing import Any

from heymoa.infrastructure.external.http import (
    FailureError,
    Json,
    Transport,
    as_dict,
    bearer,
    request,
    rows,
)

__all__ = [
    "ACCEPT",
    "API",
    "PAGE_SIZE",
    "create_issue",
    "describe",
    "list_repos",
    "search_issues",
]

API = "https://api.github.com"
ACCEPT = "application/vnd.github+json"

PAGE_SIZE = 100
"""저장소 목록 상한입니다. 전부 긁지 않습니다. 도구 결과는 checkpoint에 남아 이후
턴에 계속 실려서, 수백 개 계정을 통째로 담으면 대화가 이어질수록 무거워집니다."""

_FAILED = "GitHub 요청에 실패했습니다."


def describe(status: int, body: Json) -> FailureError | None:
    """GitHub 오류 본문을 실패로 옮깁니다. 무엇이 왜 틀렸는지가 `errors[]`에 있습니다."""
    reason = _reason(body)[:200]
    if status == 404:
        # 권한 없는 저장소도 404로 옵니다. 그대로 옮기면 유저가 있지도 않은 오타를 찾습니다.
        return FailureError(f"{_FAILED} 그런 저장소가 없거나 접근 권한이 없습니다.", detail=reason)
    return FailureError(_FAILED, detail=reason) if reason else None


def _reason(body: Json) -> str:
    if not isinstance(body, dict):
        return ""
    message = str(body.get("message", "")).strip()
    raw = body.get("errors")
    details = [
        str(error.get("message") or error.get("field") or "")
        for error in (raw if isinstance(raw, list) else [])
        if isinstance(error, dict)
    ]
    detail = "; ".join(d for d in details if d)
    return f"{message} ({detail})" if message and detail else message or detail


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": bearer(token), "Accept": ACCEPT}


async def list_repos(transport: Transport, token: str) -> list[dict[str, Any]]:
    return rows(
        await request(
            transport,
            "GET",
            f"{API}/user/repos",
            headers=_headers(token),
            params={"sort": "updated", "per_page": str(PAGE_SIZE)},
            describe=describe,
        )
    )


async def search_issues(
    transport: Transport, token: str, term: str, repo: str
) -> list[dict[str, Any]]:
    query = f"{term} type:issue" + (f" repo:{repo}" if repo else "")
    body = as_dict(
        await request(
            transport,
            "GET",
            f"{API}/search/issues",
            headers=_headers(token),
            params={"q": query, "per_page": "10"},
            describe=describe,
        )
    )
    return rows(body.get("items", []))


async def create_issue(
    transport: Transport, token: str, repo: str, title: str, body: str
) -> dict[str, Any]:
    return as_dict(
        await request(
            transport,
            "POST",
            f"{API}/repos/{repo}/issues",
            headers=_headers(token),
            json={"title": title, "body": body},
            describe=describe,
        )
    )

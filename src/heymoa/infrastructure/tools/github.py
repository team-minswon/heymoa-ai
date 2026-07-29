"""GitHub 도구 묶음. 목록 → 검색 → 생성 사슬입니다.

목록 없이 생성만 주면 모델이 `owner/name`을 지어냅니다.
"""

from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.infrastructure.agent.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.http import FailureError, as_dict, bearer, request, rows
from heymoa.infrastructure.tools.result import ToolResult, failure, success
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["SPECS", "describe"]

API = "https://api.github.com"
CREDENTIAL = "github"
BUNDLE = "github.issues"
ACCEPT = "application/vnd.github+json"

PAGE_SIZE = 100
"""저장소 목록 상한입니다. 전부 긁지 않습니다. 도구 결과는 checkpoint에 남아 이후
턴에 계속 실려서, 수백 개 계정을 통째로 담으면 대화가 이어질수록 무거워집니다."""

TRUNCATED = "\n\n(최근 갱신순 {n}개만 실었습니다. 여기 없으면 `owner/name`을 알려 주세요)"

type ToolReturn = tuple[str, ToolResult]


def describe(status: int, body: Any) -> str:
    """GitHub 오류 본문을 사람 말로 옮깁니다. 무엇이 왜 틀렸는지가 `errors[]`에 있습니다."""
    if not isinstance(body, dict):
        return ""
    message = str(body.get("message", "")).strip()
    details = [
        str(error.get("message") or error.get("field") or "")
        for error in body.get("errors", [])
        if isinstance(error, dict)
    ]
    detail = "; ".join(d for d in details if d)
    joined = f"{message} ({detail})" if message and detail else message or detail
    if status == 404:
        # 권한 없는 저장소도 404로 옵니다. 그대로 옮기면 유저가 있지도 않은 오타를 찾습니다.
        joined = f"{joined + ' — ' if joined else ''}그런 저장소가 없거나 접근 권한이 없습니다."
    return f"GitHub 요청에 실패했습니다: {joined}"[:200] if joined else ""


def _headers(runtime: ToolRuntime[AgentContext]) -> dict[str, str]:
    return {"Authorization": bearer(runtime, CREDENTIAL), "Accept": ACCEPT}


def build_list_repos(deps: ToolDeps) -> BaseTool:
    @tool("github_list_repos", response_format="content_and_artifact")
    async def github_list_repos(runtime: ToolRuntime[AgentContext]) -> ToolReturn:
        """접근할 수 있는 GitHub 저장소를 최근 갱신순으로 돌려줍니다.

        이슈를 만들기 전에 이 목록에서 `repo`(`owner/name`)를 고릅니다. 이름을
        지어내지 마세요. 목록에 없으면 사용자에게 `owner/name`을 물어보세요.
        """
        try:
            repos = rows(
                await request(
                    deps,
                    "GET",
                    f"{API}/user/repos",
                    headers=_headers(runtime),
                    params={"sort": "updated", "per_page": str(PAGE_SIZE)},
                    describe=describe,
                )
            )
        except FailureError as exc:
            return failure(str(exc))
        if not repos:
            return success("접근할 수 있는 GitHub 저장소가 없습니다.")
        listed = "\n".join(
            f"- {repo.get('full_name')} ({'private' if repo.get('private') else 'public'})"
            for repo in repos
        )
        # 한 페이지가 꽉 찼으면 뒤에 더 있을 수 있습니다. 잘렸다고 말해야 모델이
        # 목록에 없는 저장소의 이름을 지어내지 않습니다.
        if len(repos) >= PAGE_SIZE:
            listed += TRUNCATED.format(n=PAGE_SIZE)
        return success(listed)

    return github_list_repos


def build_search_issues(deps: ToolDeps) -> BaseTool:
    @tool("github_search_issues", response_format="content_and_artifact")
    async def github_search_issues(
        term: str, runtime: ToolRuntime[AgentContext], repo: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 제목과 본문으로 찾습니다.

        `repo`는 `owner/name`이고 비우면 접근 가능한 전체에서 찾습니다.
        같은 이슈를 두 번 만들지 않게 생성 전에 이걸로 확인합니다.
        """
        query = f"{term} type:issue" + (f" repo:{repo}" if repo else "")
        try:
            body = as_dict(
                await request(
                    deps,
                    "GET",
                    f"{API}/search/issues",
                    headers=_headers(runtime),
                    params={"q": query, "per_page": "10"},
                    describe=describe,
                )
            )
            items = rows(body.get("items", []))
        except FailureError as exc:
            return failure(str(exc))
        if not items:
            return success("그 조건으로 찾은 GitHub 이슈가 없습니다.")
        return success(
            "\n".join(
                f"- #{item.get('number')} {item.get('title')} ({item.get('state')}) "
                f"{item.get('html_url')}"
                for item in items
            )
        )

    return github_search_issues


def build_create_issue(deps: ToolDeps) -> BaseTool:
    @tool("github_create_issue", response_format="content_and_artifact")
    async def github_create_issue(
        repo: str, title: str, runtime: ToolRuntime[AgentContext], body: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 만듭니다. 실행 전에 사용자 승인을 받습니다.

        `repo`는 `owner/name`이고 저장소 목록에서 고릅니다.
        """
        try:
            created = as_dict(
                await request(
                    deps,
                    "POST",
                    f"{API}/repos/{repo}/issues",
                    headers=_headers(runtime),
                    json={"title": title, "body": body},
                    describe=describe,
                )
            )
        except FailureError as exc:
            return failure(str(exc))
        if not created.get("html_url"):
            return failure("이슈를 만들지 못했습니다.")
        url = str(created["html_url"])
        return success(f"이슈 #{created.get('number')}를 만들었습니다: {url}", url=url)

    return github_create_issue


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="github.list_repos",
        bundle=BUNDLE,
        kind="read",
        credential=CREDENTIAL,
        build=build_list_repos,
    ),
    ToolSpec(
        name="github.search_issues",
        bundle=BUNDLE,
        kind="read",
        credential=CREDENTIAL,
        build=build_search_issues,
    ),
    ToolSpec(
        name="github.create_issue",
        bundle=BUNDLE,
        kind="write",
        credential=CREDENTIAL,
        build=build_create_issue,
    ),
)

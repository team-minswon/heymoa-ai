"""GitHub 도구 묶음.

**Linear와 같은 사슬을 갖습니다.** `list_repos` → (`search_issues`) → `create_issue`.
예전에는 생성 하나뿐이라 모델이 `owner/name`을 지어내야 했고, 실패해도 이유가 안 나왔습니다.
provider가 무엇을 갖춰야 하는지 정한 것이 없어서 두 번째 연동이 첫 번째의 1/4만
구현된 채 들어왔습니다.
"""

from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.http import (
    FailureError,
    as_dict,
    as_list,
    bearer,
    request,
)
from heymoa_ai.infrastructure.chat.tools.result import failure, success
from heymoa_ai.infrastructure.chat.tools.spec import ToolReturn, ToolSpec
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["SPECS", "describe"]

API = "https://api.github.com"
CREDENTIAL = "github"
ACCEPT = "application/vnd.github+json"

PAGE_SIZE = 100
"""저장소 목록 상한입니다. GitHub이 한 요청에 허용하는 최대이기도 합니다.

**전부 긁어오지 않습니다.** 도구 결과는 `ToolMessage`로 checkpoint에 남아 그 chat의
모든 후속 턴 프롬프트에 계속 실립니다. 저장소가 수백 개인 계정에서 전체를 담으면
대화가 이어질수록 프롬프트가 커집니다.

대신 **잘렸을 때 잘렸다고 말합니다.** 목록에 없으면 사용자가 `owner/name`을 직접
알려주면 되고 `github_create_issue`가 그것을 그대로 받습니다.
"""

TRUNCATED = "\n\n(최근 갱신순 {n}개만 실었습니다. 여기 없으면 `owner/name`을 알려 주세요)"


def describe(status: int, body: Any) -> str:
    """GitHub 오류 본문을 사람 말로 옮깁니다.

    **이게 없으면 422가 `외부 도구가 422를 돌려줬습니다`로 끝납니다.** GitHub은 무엇이
    왜 틀렸는지를 `errors[].message`나 `errors[].field`에 담아 주는데 그걸 버리고
    있었습니다. 사용자는 제목이 비었는지 저장소가 없는지 모른 채로 남습니다.
    """
    if not isinstance(body, dict):
        return ""
    message = str(body.get("message", "")).strip()
    details = [
        str(e.get("message") or e.get("field") or "")
        for e in body.get("errors", [])
        if isinstance(e, dict)
    ]
    detail = "; ".join(d for d in details if d)
    joined = f"{message} ({detail})" if message and detail else message or detail
    if status == 404:
        # **GitHub은 권한이 없는 저장소도 404로 가립니다.** 표준 본문이 `Not Found` 하나라
        # 그대로 옮기면 유저가 있지도 않은 오타를 찾습니다. 항상 덧붙입니다.
        joined = f"{joined + ' — ' if joined else ''}그런 저장소가 없거나 접근 권한이 없습니다."
    return f"GitHub 요청에 실패했습니다: {joined}"[:200] if joined else ""


def _headers(runtime: ToolRuntime[ChatContext]) -> dict[str, str]:
    return {"Authorization": bearer(runtime, CREDENTIAL), "Accept": ACCEPT}


def build_list_repos(deps: ChatDeps) -> BaseTool:
    @tool("github_list_repos", response_format="content_and_artifact")
    async def github_list_repos(runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """접근할 수 있는 GitHub 저장소를 **최근 갱신순으로** 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `repo`(`owner/name`)를 고릅니다.
        **저장소 이름을 지어내지 마세요.** 여럿이면 사용자에게 물어봅니다.

        목록이 잘렸다고 나오는데 원하는 저장소가 없으면 사용자에게 `owner/name`을
        물어보세요. `github_create_issue`가 그 값을 그대로 받습니다.
        """
        try:
            repos = as_list(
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
            f"- {r.get('full_name')} ({'private' if r.get('private') else 'public'})"
            for r in repos
            if isinstance(r, dict)
        )
        # 한 페이지가 꽉 찼으면 뒤에 더 있을 수 있습니다. 모델이 "전부다"라고 믿으면
        # 목록에 없는 저장소를 요청받았을 때 이름을 지어냅니다.
        if len(repos) >= PAGE_SIZE:
            listed += TRUNCATED.format(n=PAGE_SIZE)
        return success(listed)

    return github_list_repos


def build_search_issues(deps: ChatDeps) -> BaseTool:
    @tool("github_search_issues", response_format="content_and_artifact")
    async def github_search_issues(
        term: str, runtime: ToolRuntime[ChatContext], repo: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 제목·본문으로 찾습니다.

        `repo`는 `owner/name` 형식이고 비우면 접근 가능한 전체에서 찾습니다.
        같은 이슈를 두 번 만들지 않으려면 `github_create_issue` 전에 이걸로 확인합니다.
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
        except FailureError as exc:
            return failure(str(exc))
        items = body.get("items", [])
        if not items:
            return success("그 조건으로 찾은 GitHub 이슈가 없습니다.")
        return success(
            "\n".join(
                f"- #{i.get('number')} {i.get('title')} ({i.get('state')}) {i.get('html_url')}"
                for i in items
                if isinstance(i, dict)
            )
        )

    return github_search_issues


def build_create_issue(deps: ChatDeps) -> BaseTool:
    @tool("github_create_issue", response_format="content_and_artifact")
    async def github_create_issue(
        repo: str, title: str, runtime: ToolRuntime[ChatContext], body: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 만듭니다. **승인이 필요한 도구입니다.**

        `repo`는 `owner/name` 형식이고 `github_list_repos` 결과에서 고릅니다.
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
    ToolSpec(name="github.list_repos", kind="read", credential=CREDENTIAL, build=build_list_repos),
    ToolSpec(
        name="github.search_issues", kind="read", credential=CREDENTIAL, build=build_search_issues
    ),
    ToolSpec(
        name="github.create_issue", kind="write", credential=CREDENTIAL, build=build_create_issue
    ),
)

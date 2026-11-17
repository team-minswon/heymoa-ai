"""GitHub 도구 묶음. 목록 → 검색 → 생성 사슬입니다.

목록 없이 생성만 주면 모델이 `owner/name`을 지어냅니다.
"""

from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.external import github
from heymoa.infrastructure.tools.boundary import ToolReturn, external_tool
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["BUNDLE", "CREDENTIAL", "tool_specs"]

CREDENTIAL = "github"
BUNDLE = "github.issues"

TRUNCATED = "\n\n(최근 갱신순 {n}개만 실었습니다. 여기 없으면 `owner/name`을 알려 주세요)"


def build_list_repos(deps: ToolDeps) -> BaseTool:
    @external_tool("github_list_repos")
    async def github_list_repos(runtime: ToolRuntime[AgentContext]) -> ToolReturn:
        """접근할 수 있는 GitHub 저장소를 최근 갱신순으로 돌려줍니다.

        이슈를 만들기 전에 이 목록에서 `repo`(`owner/name`)를 고릅니다. 이름을
        지어내지 마세요. 목록에 없으면 사용자에게 `owner/name`을 물어보세요.
        """
        repos = await github.list_repos(deps.external, runtime.context.token(CREDENTIAL))
        if not repos:
            return succeeded_with("접근할 수 있는 GitHub 저장소가 없습니다.", found=0)
        listed = "\n".join(
            f"- {repo.get('full_name')} ({'private' if repo.get('private') else 'public'})"
            for repo in repos
        )
        # 한 페이지가 꽉 찼으면 뒤에 더 있을 수 있습니다. 잘렸다고 말해야 모델이
        # 목록에 없는 저장소의 이름을 지어내지 않습니다.
        if len(repos) >= github.PAGE_SIZE:
            listed += TRUNCATED.format(n=github.PAGE_SIZE)
        return succeeded_with(listed, found=len(repos))

    return github_list_repos


def build_search_issues(deps: ToolDeps) -> BaseTool:
    @external_tool("github_search_issues")
    async def github_search_issues(
        term: str, runtime: ToolRuntime[AgentContext], repo: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 제목과 본문으로 찾습니다.

        `repo`는 `owner/name`이고 비우면 접근 가능한 전체에서 찾습니다.
        같은 이슈를 두 번 만들지 않게 생성 전에 이걸로 확인합니다.
        """
        items = await github.search_issues(
            deps.external, runtime.context.token(CREDENTIAL), term, repo
        )
        if not items:
            return succeeded_with("그 조건으로 찾은 GitHub 이슈가 없습니다.", found=0)
        return succeeded_with("\n".join(_issue_line(item) for item in items), found=len(items))

    return github_search_issues


def build_create_issue(deps: ToolDeps) -> BaseTool:
    @external_tool("github_create_issue", writes_allowed=deps.external_writes)
    async def github_create_issue(
        repo: str, title: str, runtime: ToolRuntime[AgentContext], body: str = ""
    ) -> ToolReturn:
        """GitHub 이슈를 만듭니다. 실행 전에 사용자 승인을 받습니다.

        `repo`는 `owner/name`이고 저장소 목록에서 고릅니다. 만들기 전에
        `github_search_issues`로 같은 제목이 이미 있는지 확인해 주세요.
        """
        # GitHub REST에는 멱등 키가 없습니다. Linear처럼 재개 중복을 API로 막지
        # 못해서 생성 전 검색으로만 줄입니다. 남은 창은 handover에 적혀 있습니다.
        created = await github.create_issue(
            deps.external, runtime.context.token(CREDENTIAL), repo, title, body
        )
        if not created.get("html_url"):
            return failed_with("이슈를 만들지 못했습니다.")
        url = str(created["html_url"])
        return succeeded_with(
            deps.phrases.get(
                "code/chat/card/github-created", "이슈 #{number}를 만들었습니다: {url}"
            ).format(number=created.get("number"), url=url),
            url=url,
        )

    return github_create_issue


def _issue_line(item: Mapping[str, Any]) -> str:
    return (
        f"- #{item.get('number')} {item.get('title')} ({item.get('state')}) {item.get('html_url')}"
    )


def summarize_list_repos(args: Mapping[str, Any]) -> str:
    """★ **시제를 안 씁니다.** 이 한 줄은 도는 동안과 끝난 뒤 **양쪽에서** 그대로 서 있습니다
    (`tool_call_result` 는 조회 결과 본문을 안 싣습니다). 「…하는 중」이면 체크 표시가 붙은
    완료된 줄에 「검색 중」이 남습니다. 도는지 끝났는지는 web 의 빛과 점이 말합니다."""
    return card_text("code/chat/card/github-repos", "GitHub 저장소 목록")


def summarize_search_issues(args: Mapping[str, Any]) -> str:
    term = to_one_line(args.get("term"))
    return (
        f'{card_text("code/chat/card/github-search", "GitHub 이슈 검색")} · "{term}"'
        if term
        else card_text("code/chat/card/github-search", "GitHub 이슈 검색")
    )


def summarize_create_issue(args: Mapping[str, Any]) -> str:
    """★ **계약 이름을 안 쓴다.** 승인 카드의 「무엇을 승인하나」다 — 사람에게 동의를
    구하는 자리에 함수 이름이 서 있으면 안 된다."""
    title = to_one_line(args.get("title"))
    return (
        f"{card_text('code/chat/card/github-create', 'GitHub 이슈 만들기')} · {title}"
        if title
        else card_text("code/chat/card/github-create", "GitHub 이슈 만들기")
    )


def card_create_issue(args: Mapping[str, Any]) -> dict[str, Any]:
    """승인 카드입니다. 저장소는 `owner/name` 이름이라 그대로 적습니다."""
    card: dict[str, Any] = {
        "title": card_text("code/chat/card/github-create", "GitHub 이슈 만들기"),
        "fields": [],
    }
    if title := to_one_line(args.get("title")):
        card["target"] = title
    if repo := to_one_line(args.get("repo")):
        card["fields"].append(
            {"label": card_text("code/chat/card/repository", "저장소"), "value": repo}
        )
    if isinstance(body := args.get("body"), str) and body.strip():
        card["body"] = {"label": card_text("code/chat/card/body", "본문"), "text": body}
    return card


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    """예산을 얹은 선언입니다. 상한은 정책이 정합니다."""
    return (
        ToolSpec(
            name="github.list_repos",
            bundle=BUNDLE,
            kind="read",
            credential=CREDENTIAL,
            build=build_list_repos,
            summarize=summarize_list_repos,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="github.search_issues",
            bundle=BUNDLE,
            kind="read",
            credential=CREDENTIAL,
            build=build_search_issues,
            summarize=summarize_search_issues,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="github.create_issue",
            bundle=BUNDLE,
            kind="write",
            credential=CREDENTIAL,
            build=build_create_issue,
            summarize=summarize_create_issue,
            card=card_create_issue,
            max_chars=limits.tool_result_chars,
        ),
    )

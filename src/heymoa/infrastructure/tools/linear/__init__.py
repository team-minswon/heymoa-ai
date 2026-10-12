"""Linear 도구 묶음.

두 사슬입니다. 만들 때는 `list_teams` → `list_team_options` → `create_issue`,
고칠 때는 `search_issues` → `update_issue`입니다.
"""

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.external.linear import CREDENTIAL
from heymoa.infrastructure.tools.linear.issues import (
    build_create_issue,
    build_search_issues,
    build_update_issue,
    card_create_issue,
    card_update_issue,
    read_issue,
    read_names,
    summarize_create_issue,
    summarize_search_issues,
    summarize_update_issue,
)
from heymoa.infrastructure.tools.linear.options import (
    build_list_team_options,
    build_list_teams,
    summarize_list_team_options,
    summarize_list_teams,
)
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["BUNDLE", "tool_specs"]

BUNDLE = "linear.issues"


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    """예산을 얹은 선언입니다. 상한은 정책이 정합니다."""
    return (
        ToolSpec(
            name="linear.list_teams",
            bundle=BUNDLE,
            kind="read",
            credential=CREDENTIAL,
            build=build_list_teams,
            summarize=summarize_list_teams,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="linear.list_team_options",
            bundle=BUNDLE,
            kind="read",
            credential=CREDENTIAL,
            build=build_list_team_options,
            summarize=summarize_list_team_options,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="linear.search_issues",
            bundle=BUNDLE,
            kind="read",
            credential=CREDENTIAL,
            build=build_search_issues,
            summarize=summarize_search_issues,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="linear.create_issue",
            bundle=BUNDLE,
            kind="write",
            credential=CREDENTIAL,
            build=build_create_issue,
            summarize=summarize_create_issue,
            card=card_create_issue,
            names=read_names,
            max_chars=limits.tool_result_chars,
        ),
        ToolSpec(
            name="linear.update_issue",
            bundle=BUNDLE,
            kind="write",
            credential=CREDENTIAL,
            build=build_update_issue,
            summarize=summarize_update_issue,
            card=card_update_issue,
            prepare=read_issue,
            names=read_names,
            max_chars=limits.tool_result_chars,
        ),
    )

"""Linear 도구 묶음.

두 사슬입니다. 만들 때는 `list_teams` → `list_team_options` → `create_issue`,
고칠 때는 `search_issues` → `update_issue`입니다.

`ISSUE_FIELDS`·`create_variables`·`update_variables`는 승인 카드도 읽습니다.
카드가 판정을 따로 구현하면 카드와 실제 요청이 어긋납니다.
"""

from heymoa.infrastructure.tools.linear.client import BUNDLE, CREDENTIAL
from heymoa.infrastructure.tools.linear.issues import (
    ISSUE_FIELDS,
    build_create_issue,
    build_search_issues,
    build_update_issue,
    create_variables,
    update_variables,
)
from heymoa.infrastructure.tools.linear.options import build_list_team_options, build_list_teams
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["ISSUE_FIELDS", "SPECS", "create_variables", "update_variables"]

SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="linear.list_teams",
        bundle=BUNDLE,
        kind="read",
        credential=CREDENTIAL,
        build=build_list_teams,
    ),
    ToolSpec(
        name="linear.list_team_options",
        bundle=BUNDLE,
        kind="read",
        credential=CREDENTIAL,
        build=build_list_team_options,
    ),
    ToolSpec(
        name="linear.search_issues",
        bundle=BUNDLE,
        kind="read",
        credential=CREDENTIAL,
        build=build_search_issues,
    ),
    ToolSpec(
        name="linear.create_issue",
        bundle=BUNDLE,
        kind="write",
        credential=CREDENTIAL,
        build=build_create_issue,
    ),
    ToolSpec(
        name="linear.update_issue",
        bundle=BUNDLE,
        kind="write",
        credential=CREDENTIAL,
        build=build_update_issue,
    ),
)

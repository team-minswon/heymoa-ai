"""팀·팀 옵션 도구. 만들기 사슬의 앞 두 단계입니다.

각 단계가 다음 단계의 인자를 줍니다. 이게 없으면 모델이 id를 지어냅니다.
"""

from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.infrastructure.external.linear import CREDENTIAL, options
from heymoa.infrastructure.tools.boundary import ToolReturn, external_tool
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import succeeded_with
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["build_list_team_options", "build_list_teams"]

SECTION_CHARS = 900
"""섹션 하나의 글자 예산입니다. 통짜 상한으로 끝에서 자르면 뒤 섹션(상태·라벨)이
통째로 사라지고, 모델은 빠졌다는 것조차 모릅니다. 넷을 합쳐도 도구 상한 안입니다."""

SECTION_CUT = "- (뒤는 생략했습니다. 여기 없는 것을 찾는다면 사용자에게 이름을 물어봐 주세요)"

SECTION_TITLES = (
    ("projects", "프로젝트"),
    ("members", "담당자"),
    ("states", "상태"),
    ("labels", "라벨"),
)


def _section(title: str, lines: list[str]) -> str:
    """`[제목]` 아래 예산까지만 싣고, 잘랐으면 그 사실을 섹션 안에 적습니다."""
    kept: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > SECTION_CHARS:
            kept.append(SECTION_CUT)
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join([f"[{title}]", *kept])


def build_list_teams(deps: ToolDeps) -> BaseTool:
    @external_tool("linear_list_teams")
    async def linear_list_teams(runtime: ToolRuntime[AgentContext]) -> ToolReturn:
        """Linear 팀 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `team_id`를 고릅니다. 팀이 하나면 그것을 쓰고,
        여럿이면 사용자에게 이름으로 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        found = await options.list_teams(deps.external, runtime.context.token(CREDENTIAL))
        if not found:
            return succeeded_with("연동된 Linear 워크스페이스에 팀이 없습니다.", found=0)
        return succeeded_with(
            "\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in found),
            found=len(found),
        )

    return linear_list_teams


def build_list_team_options(deps: ToolDeps) -> BaseTool:
    @external_tool("linear_list_team_options")
    async def linear_list_team_options(
        team_id: str, runtime: ToolRuntime[AgentContext]
    ) -> ToolReturn:
        """팀 하나의 프로젝트·담당자 후보·상태·라벨을 한 번에 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 이슈를 만들거나 고치기 전에
        이 도구로 `project_id`·`assignee_id`·`state_id`·`label_ids`를 고릅니다.
        후보가 하나면 그것을 쓰고, 여럿이면 사용자에게 이름으로 물어봅니다.
        id는 사용자에게 보여주지 않습니다.

        프로젝트는 상태가 함께 나옵니다. `completed`인 프로젝트에는 새 이슈를 넣지 않습니다.

        섹션 끝에 `(뒤는 생략했습니다)`가 있으면 그 목록이 잘린 것입니다. 찾는 이름이
        안 보이면 없다고 단정하지 말고 사용자에게 물어봅니다.
        """
        found = await options.team_options(
            deps.external, runtime.context.token(CREDENTIAL), team_id
        )
        parts = [
            _section(title, _lines(key, found[key])) for key, title in SECTION_TITLES if found[key]
        ]
        if not parts:
            return succeeded_with(
                "그 팀에서 찾은 항목이 없습니다. 프로젝트·담당자 없이 만들 수 있습니다."
            )
        return succeeded_with("\n".join(parts))

    return linear_list_team_options


def _lines(key: str, found: list[dict[str, Any]]) -> list[str]:
    """프로젝트만 상태를 같이 씁니다. `completed`에 새 이슈를 넣지 않게 하려는 것입니다."""
    if key == "projects":
        return [f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in found]
    return [f"- {n['name']} · id: {n['id']}" for n in found]


def summarize_list_teams(args: Mapping[str, Any]) -> str:
    """인자가 없는 도구입니다. **그래도 한 줄은 있어야 합니다** — 없으면 화면의 「단계」에
    계약 이름(`linear.list_teams`)이 그대로 서고, 그것은 사람에게 쓴 말이 아닙니다.

    ★ **시제를 안 씁니다.** 도는 동안과 끝난 뒤 양쪽에서 그대로 서 있는 줄입니다."""
    return card_text("code/chat/card/linear-teams", "Linear 팀 목록")


def summarize_list_team_options(args: Mapping[str, Any]) -> str:
    return card_text("code/chat/card/linear-options", "Linear 프로젝트·담당자·상태")

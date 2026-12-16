"""`WriteOp` 한 줄에서 승인을 거쳐 server 에 쓰는 도구를 만듭니다."""

from collections.abc import Callable, Mapping
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa.calls import (
    ARGS_DIGEST,
    CARD_DIGEST,
    approval_id_of,
    args_digest,
    befores_of,
    names_of,
)
from heymoa.infrastructure.tools.heymoa.writes.bodies import (
    MissingBeforeError,
    NothingToChangeError,
)
from heymoa.infrastructure.tools.heymoa.writes.ops import WriteOp
from heymoa.infrastructure.tools.heymoa.writes.results import (
    render_result,
    shown_result,
    subject_of,
)
from heymoa.infrastructure.tools.result import ToolResult, failed_with
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["FAILURES", "NO_APPROVAL", "NO_BEFORE", "build_write"]

NO_SERVER = "heymoa 쓰기를 이 환경에서 쓸 수 없습니다. 무엇을 바꿀지까지만 안내합니다."
NO_APPROVAL = (
    "이 쓰기의 승인 기록을 찾지 못해 보내지 않았습니다. 다시 부르면 새 승인 카드가 섭니다."
)
NO_BEFORE = "바뀌기 전 값을 server 에서 읽지 못해 보내지 않았습니다. 대상 id 가 맞는지 확인하고 다시 부릅니다."
NOTHING = "바꿀 칸이 없습니다. 바꿀 값을 채워 다시 부릅니다."
CHANGED = (
    "승인 카드에 보인 인자와 지금 인자가 달라 보내지 않았습니다. 다시 부르면 새 승인 카드가 섭니다."
)

FAILURES: Mapping[AgentApiFailure, str] = {
    AgentApiFailure.UNAVAILABLE: "heymoa server 가 답하지 않아 반영됐는지 알 수 없습니다. 사용자에게 화면에서 확인해 달라고 알립니다.",
    AgentApiFailure.SCOPE_DENIED: "이 대화의 워크스페이스나 범위 밖이라 바꿀 수 없습니다. 사용자에게 그 이유를 알립니다.",
    AgentApiFailure.APPROVAL_INVALID: "승인과 요청이 맞지 않아 server 가 거절했습니다. 같은 쓰기를 다시 부르면 새 승인 카드가 섭니다.",
    AgentApiFailure.MAIL_LIMIT: "오늘은 회의 결과 메일을 더 보낼 수 없습니다. 사용자에게 내일 다시 보내야 한다고 알립니다.",
    AgentApiFailure.NOT_FOUND: "대상을 찾지 못했습니다. 지워졌거나 id 가 틀렸습니다. 읽기 도구로 다시 확인합니다.",
    AgentApiFailure.TURN_GONE: "이 대화 턴이 끝나 더 진행할 수 없습니다. 다시 부르지 말고, 사용자에게 새로 요청해 달라고 알립니다.",
    AgentApiFailure.INVALID_REQUEST: "server 가 요청 값을 거절했습니다. 자료의 이유를 보고 값을 고치거나, 고칠 수 없으면 사용자에게 알립니다.",
    AgentApiFailure.REFUSED: "지금 상태에서는 바꿀 수 없다고 server 가 거절했습니다(확정된 검토, 끝나지 않은 회의 같은 것). 이유를 사용자에게 알립니다.",
    AgentApiFailure.INVALID_RESPONSE: "server 응답을 읽지 못해 반영됐는지 알 수 없습니다. 사용자에게 화면에서 확인해 달라고 알립니다.",
}
"""실패했을 때 모델에게 가는 문장입니다."""


type CardDigest = Callable[[Mapping[str, Any], Any, Mapping[str, str]], str]
"""(인자, 바뀌기 전 값, 이름 표) → 승인 카드의 지문입니다."""


def build_write(op: WriteOp, deps: ToolDeps, card_digest: CardDigest) -> BaseTool:
    async def run(runtime: ToolRuntime[AgentContext], **given: Any) -> tuple[str, ToolResult]:
        metrics = runtime.context.metrics
        if deps.heymoa is None:
            metrics.record_write(op.name, "no_server")
            return failed_with(NO_SERVER)
        approval_id = approval_id_of(runtime)
        if not approval_id:
            metrics.record_write(op.name, "no_approval")
            return failed_with(NO_APPROVAL)
        parsed = op.args.model_validate(given)
        ids = parsed.model_dump(exclude={"runtime"})
        names = names_of(runtime)
        if names.get(ARGS_DIGEST) != args_digest(ids):
            metrics.record_write(op.name, "changed")
            return failed_with(CHANGED)
        try:
            body = op.body(parsed, befores_of(runtime))
        except MissingBeforeError:
            metrics.record_write(op.name, "no_before")
            return failed_with(NO_BEFORE)
        except NothingToChangeError:
            metrics.record_write(op.name, "nothing")
            return failed_with(NOTHING)
        if names.get(CARD_DIGEST) != card_digest(given, befores_of(runtime), names):
            metrics.record_write(op.name, "changed")
            return failed_with(CHANGED)
        turn = runtime.context.turn
        try:
            outcome = await deps.heymoa.write(op.method, op.path, turn, ids, approval_id, body)
        except AgentApiError as error:
            metrics.record_write(op.name, error.failure.value)
            return failed_with(FAILURES[error.failure], detail=error.detail)
        metrics.record_write(op.name, "ok")
        shown = shown_result(op, outcome, subject_of(op, ids, names), phrases=deps.phrases)
        return ToolResult(text=render_result(op, outcome), outcome=shown).as_tool_return()

    return StructuredTool.from_function(
        coroutine=run,
        name=op.name,
        description=op.description,
        args_schema=op.args,
        response_format="content_and_artifact",
    )

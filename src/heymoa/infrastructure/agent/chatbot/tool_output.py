"""도구 결과를 상태에 넣기 전에 다듬는 자리. 직결과 provider가 같이 씁니다.

둘이 따로 다듬으면 상한과 성패 판정이 갈립니다. 갈리면 같은 도구가 어디서
불렸는지에 따라 다른 크기로 checkpoint에 남습니다.
"""

from collections.abc import Mapping
from dataclasses import replace

from langchain_core.messages import ToolMessage
from langgraph.types import Command

from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["ToolOutput", "normalize_output", "refuse_call"]

type ToolOutput = ToolMessage | Command[object]


def refuse_call(
    call: Mapping[str, object], content: str, *, status: str = "success"
) -> ToolMessage:
    """실행하지 않고 답만 답니다.

    답 없는 `tool_call`이 이력에 남으면 다음 모델 호출이 400으로 죽습니다.
    실행을 막는 것과 답을 안 하는 것은 다릅니다.
    """
    return ToolMessage(
        content=content,
        tool_call_id=str(call["id"]),
        name=str(call["name"]),
        status=status,
    )


def normalize_output(catalog: ToolCatalog, output: ToolOutput) -> ToolOutput:
    """상한까지 줄이고 성패를 `status`에 싣습니다.

    성패가 문자열 규약이 아니라 `artifact`에 있습니다. 잘린 본문을 `artifact`에도
    같이 반영해서, 재개된 대화가 상한 전 본문을 보지 않게 합니다.
    """
    if not isinstance(output, ToolMessage):
        return output
    content = catalog.clamp_result(str(output.name or ""), str(output.content))
    result = ToolResult.from_artifact(output.artifact)
    failed = output.status == "error" or (result is not None and result.failed)
    return ToolMessage(
        content=content,
        tool_call_id=output.tool_call_id,
        name=output.name,
        artifact=replace(result, text=content) if result is not None else output.artifact,
        status="error" if failed else "success",
    )

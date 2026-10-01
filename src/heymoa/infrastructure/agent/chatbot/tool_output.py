"""도구 결과를 상태에 넣기 전에 다듬는 자리. 직결과 provider가 같이 씁니다.

둘이 따로 다듬으면 상한과 성패 판정이 갈립니다. 갈리면 같은 도구가 어디서
불렸는지에 따라 다른 크기로 checkpoint에 남습니다.
"""

from collections.abc import Mapping
from dataclasses import replace

from langchain_core.messages import ToolMessage
from langgraph.types import Command

from heymoa.infrastructure.rendering.data_tags import fence, notice
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["ToolOutput", "normalize_output", "refuse_call"]

type ToolOutput = ToolMessage | Command[object]


def refuse_call(
    call: Mapping[str, object], content: str, *, status: str = "success"
) -> ToolMessage:
    """실행하지 않고 답만 답니다.

    답 없는 `tool_call`이 이력에 남으면 다음 모델 호출이 400으로 죽습니다.
    실행을 막는 것과 답을 안 하는 것은 다릅니다. 답은 heymoa 의 안내라 안내 태그로 감쌉니다.
    """
    return ToolMessage(
        content=notice(content),
        tool_call_id=str(call["id"]),
        name=str(call["name"]),
        status=status,
    )


def normalize_output(catalog: ToolCatalog, output: ToolOutput) -> ToolOutput:
    """상한까지 줄이고 성패를 `status`에 싣습니다.

    성패가 문자열 규약이 아니라 `artifact`에 있습니다. 잘린 본문을 `artifact`에도
    같이 반영해서, 재개된 대화가 상한 전 본문을 보지 않게 합니다.

    성공한 결과는 자료 태그로, 실패는 안내 태그로 감쌉니다. 전사에 「다시 부르지 않습니다」가
    섞여 와도 자료 태그 안이라 호출 안내로 읽히지 않습니다. 실패에 딸린 바깥 서비스의 오류
    본문(`ToolResult.detail`)은 안내 태그에 넣지 않고 자료 태그로 뒤에 붙입니다.
    """
    if not isinstance(output, ToolMessage):
        return output
    name = str(output.name or "")
    clamped = catalog.clamp_result(name, str(output.content))
    result = ToolResult.from_artifact(output.artifact)
    failed = output.status == "error" or (result is not None and result.failed)
    content = _failure(name, clamped, result) if failed else fence(name, clamped)
    return ToolMessage(
        content=content,
        tool_call_id=output.tool_call_id,
        name=output.name,
        artifact=replace(result, text=content) if result is not None else output.artifact,
        status="error" if failed else "success",
    )


def _failure(name: str, guidance: str, result: ToolResult | None) -> str:
    detail = fence(name, result.detail) if result is not None else ""
    return f"{notice(guidance)}\n{detail}" if detail else notice(guidance)

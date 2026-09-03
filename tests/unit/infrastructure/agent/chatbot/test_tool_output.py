"""도구 결과를 상태에 넣기 전에 다듬는 자리. 직결과 provider가 같이 씁니다.

둘이 따로 다듬으면 상한과 성패 판정이 갈립니다. 갈리면 같은 도구가 어디서 불렸는지에
따라 다른 크기로 checkpoint에 남습니다.
"""

from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output, refuse_call
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from tests.factories.policies import RENDERING

CATALOG = default_catalog(RENDERING)
CALL = {"id": "c1", "name": "notes_read"}


def _normalized(message: ToolMessage) -> ToolMessage:
    output = normalize_output(CATALOG, message)
    assert isinstance(output, ToolMessage)
    return output


def test_상한을_넘으면_본문을_줄인다() -> None:
    long_text = "\n".join(["가" * 200] * 200)
    content, artifact = succeeded_with(long_text)

    clamped = _normalized(
        ToolMessage(content=content, tool_call_id="c1", name="notes_read", artifact=artifact)
    )

    assert len(str(clamped.content)) < len(long_text)


def test_상한을_넘으면_artifact도_같이_줄인다() -> None:
    """**본문만 줄이면 상한이 동작하지 않습니다.** `artifact`에 원문이 남고 그것도 저장됩니다."""
    long_text = "\n".join(["가" * 200] * 200)
    content, artifact = succeeded_with(long_text)

    clamped = _normalized(
        ToolMessage(content=content, tool_call_id="c1", name="notes_read", artifact=artifact)
    )
    restored = ToolResult.from_artifact(clamped.artifact)

    assert restored is not None and restored.text == clamped.content


def test_성패를_status에_싣는다() -> None:
    """성패가 문자열 규약이 아니라 타입에 있습니다. 상태로 옮겨야 모델이 읽습니다."""
    content, artifact = failed_with("401입니다")

    normalized = _normalized(
        ToolMessage(content=content, tool_call_id="c1", name="notes_read", artifact=artifact)
    )

    assert normalized.status == "error"


def test_거절해도_답은_단다() -> None:
    """**답 없는 `tool_call`이 이력에 남으면 다음 모델 호출이 400으로 죽습니다.**

    실행을 막는 것과 답을 안 하는 것은 다릅니다.
    """
    assert refuse_call(CALL, "사용자가 거절했습니다").tool_call_id == "c1"


def test_거절의_기본은_실패가_아니다() -> None:
    """사용자가 막은 것은 도구의 실패가 아닙니다. 실패로 세면 provider가 일찍 끊깁니다."""
    assert refuse_call(CALL, "사용자가 거절했습니다").status == "success"

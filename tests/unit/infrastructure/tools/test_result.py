"""도구 하나의 결과. **성패가 문자열 규약이 아니라 타입에 있습니다.**

실패 문구가 늘어도 안 놓칩니다. 대신 checkpoint 왕복을 견뎌야 합니다.
"""

from langchain_core.messages import ToolMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with


def test_성공은_실패가_아니다() -> None:
    _, result = succeeded_with("APP-1 이슈를 만들었습니다")

    assert not result.failed


def test_실패는_실패다() -> None:
    _, result = failed_with("이슈를 만들지 못했습니다")

    assert result.failed


def test_모델은_깨끗한_문구만_본다() -> None:
    """실패 표시를 문자열에 섞으면 모델이 그것을 답에 옮겨 적습니다."""
    content, _ = failed_with("이슈를 만들지 못했습니다")

    assert content == "이슈를 만들지 못했습니다"


def test_링크는_도구가_정한다() -> None:
    """본문에서 추측하면 조회 결과에 섞인 남의 링크를 집습니다."""
    _, result = succeeded_with("- APP-1 배포 수정 (Todo) http://x/1")

    assert result.url is None


def _round_tripped() -> object:
    """checkpoint에 넣었다 뺀 artifact입니다. `ToolMessage`에 실려서 dict가 됩니다."""
    content, artifact = failed_with("이슈를 만들지 못했습니다")
    message = ToolMessage(content=content, tool_call_id="c1", artifact=artifact)
    serializer = JsonPlusSerializer()
    return serializer.loads_typed(serializer.dumps_typed([message]))[0].artifact


def test_dict가_돼도_실패를_읽는다() -> None:
    """**`isinstance`만 보면** 재개된 대화에서 실패한 도구가 조용히 성공으로 보입니다."""
    restored = ToolResult.from_artifact(_round_tripped())

    assert restored is not None and restored.failed


def test_남의_artifact는_우리_것이_아니다() -> None:
    """도구가 artifact를 안 실었거나 다른 규약으로 실은 경우입니다."""
    assert ToolResult.from_artifact({"무관한": "값"}) is None


def test_dict가_돼도_안내를_읽는다() -> None:
    _, result = succeeded_with("본문", notice="안내")

    restored = ToolResult.from_artifact({"text": "본문", "notice": result.notice})

    assert restored is not None and restored.notice == "안내"

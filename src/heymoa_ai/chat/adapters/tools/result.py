"""도구 하나의 결과.

**성패가 타입에 있습니다.** 예전에는 실패 문자열 앞에 마커를 붙였다 떼는 방식이었고,
그 규약을 모르는 도구가 실패를 success로 흘려보낸 적이 있습니다.

LangChain의 `content_and_artifact` 규약에 실어 나릅니다. 도구가 `(text, result)`를
돌려주면 `ToolNode`가 `ToolMessage.content`와 `.artifact`로 나눠 담습니다.
모델은 `content`만 보고, 우리는 `artifact`로 성패와 링크를 읽습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["ToolResult", "failure", "success"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    """모델에게 가는 내용입니다. `ToolMessage.content`가 되고 checkpoint에 남습니다."""
    failed: bool = False
    """`tool_call_result` 이벤트의 `status`를 정합니다."""
    url: str | None = None
    """만들거나 고친 리소스 링크입니다. 없으면 SSE에서 생략됩니다.

    **본문에서 `http`로 시작하는 단어를 찾지 않습니다.** 그 추측은 조회 결과에 섞인
    남의 링크를 집었습니다.
    """

    def as_tool_return(self) -> tuple[str, "ToolResult"]:
        """`response_format="content_and_artifact"` 도구가 돌려줄 형태입니다."""
        return self.text, self

    @classmethod
    def of(cls, artifact: Any) -> "ToolResult | None":
        """`ToolMessage.artifact`를 읽습니다. 우리 것이 아니면 `None`입니다.

        **`isinstance`만으로는 안 됩니다.** checkpoint 직렬화가 dataclass를 dict로
        바꿔 놓습니다 (`JsonPlusSerializer` 왕복 확인). 재개된 대화의 메시지를 읽을 때
        `isinstance`가 조용히 실패해서 실패한 도구가 success로 보입니다.
        """
        if isinstance(artifact, cls):
            return artifact
        if isinstance(artifact, Mapping) and "text" in artifact:
            return cls(
                text=str(artifact["text"]),
                failed=bool(artifact.get("failed", False)),
                url=artifact.get("url"),
            )
        return None


def success(text: str, *, url: str | None = None) -> tuple[str, ToolResult]:
    return ToolResult(text=text, url=url).as_tool_return()


def failure(text: str) -> tuple[str, ToolResult]:
    return ToolResult(text=text, failed=True).as_tool_return()

"""도구 하나의 결과. 성패가 문자열 규약이 아니라 타입에 있습니다.

LangChain의 `content_and_artifact` 규약으로 나릅니다. 도구가 `(text, result)`를
돌려주면 `ToolMessage.content`와 `.artifact`로 나뉘어 담깁니다. 모델은 content만
보고, 성패와 링크는 artifact로 읽습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["ToolResult", "failure", "success"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    """모델에게 가는 내용입니다. checkpoint에 남습니다."""

    failed: bool = False
    url: str | None = None
    """만들거나 고친 리소스의 링크입니다. 본문에서 링크를 추측하지 않습니다.
    조회 결과에 섞인 남의 링크를 집게 됩니다."""

    def as_tool_return(self) -> tuple[str, "ToolResult"]:
        return self.text, self

    @classmethod
    def of(cls, artifact: Any) -> "ToolResult | None":
        """`ToolMessage.artifact`를 읽습니다. 우리 것이 아니면 `None`입니다.

        `isinstance`만 보면 안 됩니다. checkpoint 직렬화가 dataclass를 dict로
        바꿔 놓아서, 재개된 대화에서는 dict로 돌아옵니다.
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

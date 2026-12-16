"""도구 하나의 결과입니다. 모델은 `content` 만 보고, 성패와 링크는 `artifact` 로 읽습니다."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["ToolResult", "failed_with", "succeeded_with", "unavailable_with"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    """모델에게 가는 내용입니다."""

    failed: bool = False
    url: str | None = None
    """만들거나 고친 리소스의 링크입니다."""

    found: int | None = None
    """찾은 건수입니다. `None` 은 세지 않았다는 뜻이고 `0` 은 찾았지만 없었다는 뜻입니다."""

    detail: str = ""
    """바깥 서비스가 돌려준 실패 본문입니다. `text` 에는 heymoa 가 쓴 문장만 둡니다."""

    notice: str = ""
    """성공한 결과에 heymoa 가 덧붙이는 호출 안내입니다."""

    missed: int = 0
    """근거를 찾지 못한 하위 질문의 수입니다."""

    outcome: str = ""
    """화면에 서는 사용자용 결론 한 줄입니다. 모델에게 가는 `text` 와 따로 둡니다."""

    unavailable: bool = False
    """다시 불러도 바뀌지 않는 실패인지입니다. 이 환경에 그 색인이나 검색이 없을 때입니다."""

    def as_tool_return(self) -> tuple[str, "ToolResult"]:
        return self.text, self

    @classmethod
    def from_artifact(cls, artifact: Any) -> "ToolResult | None":
        """`ToolMessage.artifact` 를 결과로 읽습니다. checkpoint 에서 dict 로 돌아온 것도 읽습니다.

        Returns:
            우리 결과가 아니면 `None` 입니다.
        """
        if isinstance(artifact, cls):
            return artifact
        if isinstance(artifact, Mapping) and "text" in artifact:
            found = artifact.get("found")
            return cls(
                text=str(artifact["text"]),
                failed=bool(artifact.get("failed", False)),
                url=artifact.get("url"),
                found=int(found) if found is not None else None,
                detail=str(artifact.get("detail") or ""),
                notice=str(artifact.get("notice") or ""),
                missed=int(artifact.get("missed") or 0),
                outcome=str(artifact.get("outcome") or ""),
                unavailable=bool(artifact.get("unavailable", False)),
            )
        return None


def succeeded_with(
    text: str, *, url: str | None = None, found: int | None = None, notice: str = ""
) -> tuple[str, ToolResult]:
    return ToolResult(text=text, url=url, found=found, notice=notice).as_tool_return()


def failed_with(text: str, *, detail: str = "") -> tuple[str, ToolResult]:
    return ToolResult(text=text, failed=True, detail=detail).as_tool_return()


def unavailable_with(text: str) -> tuple[str, ToolResult]:
    """다시 불러도 바뀌지 않는 실패 결과를 만듭니다."""
    return ToolResult(text=text, failed=True, unavailable=True).as_tool_return()

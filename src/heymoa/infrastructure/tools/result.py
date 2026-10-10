"""도구 하나의 결과. 성패가 문자열 규약이 아니라 타입에 있습니다.

LangChain의 `content_and_artifact` 규약으로 나릅니다. 도구가 `(text, result)`를
돌려주면 `ToolMessage.content`와 `.artifact`로 나뉘어 담깁니다. 모델은 content만
보고, 성패와 링크는 artifact로 읽습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["ToolResult", "failed_with", "succeeded_with", "unavailable_with"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    """모델에게 가는 내용입니다. checkpoint에 남습니다."""

    failed: bool = False
    url: str | None = None
    """만들거나 고친 리소스의 링크입니다. 본문에서 링크를 추측하지 않습니다.
    조회 결과에 섞인 남의 링크를 집게 됩니다."""

    found: int | None = None
    """★ **몇 건을 찾았나.** 화면의 단계 줄이 「전사 검색」에서 멈추지 않고
    「전사 검색 · 3건」까지 말하게 하는 값입니다 — 찾았는지 못 찾았는지를 답 본문까지
    읽어야 아는 것이 「너무 간단하다」의 정체였습니다.

    **본문에서 세지 않습니다.** 줄 수를 세면 「없습니다」 한 줄이 1건이 되고, 여러 줄로
    적히는 항목은 부풀려집니다. 세는 곳은 목록을 손에 쥔 도구 자신입니다.

    `None` 은 「안 셌다」이고 `0` 은 「찾아봤는데 없었다」입니다. 둘을 섞지 않습니다."""

    detail: str = ""
    """바깥 서비스가 돌려준 실패 본문입니다. `text` 는 heymoa 가 쓴 문장만 둡니다.

    둘을 섞으면 GitHub·Linear 오류 본문의 「다시 호출하세요」가 heymoa 의 호출 안내로
    읽힙니다. 모델에게는 자료로 따로 실립니다."""

    notice: str = ""
    """성공한 결과에 heymoa 가 덧붙이는 호출 안내입니다(더 읽는 법 같은 것). `text` 는 자료라
    자료 태그로, 이것은 안내 태그로 따로 실립니다."""

    missed: int = 0
    """찾으러 갔는데 근거를 못 찾은 것의 수입니다. 탐색 agent 의 보고가 남긴 「못 찾은 하위 질문」이고,
    단계 줄이 「3건 · 못 찾음 1」처럼 말하게 합니다."""

    outcome: str = ""
    """사용자용 결론 한 줄입니다. 탐색 agent 보고의 결론은 위임이 끝날 때 진행 줄로(APP-848), 쓰기 도구의
    결과는 단계 카드로 섭니다. 모델에게 가는 `text` 와 칸을 나눠, 번호·id 가 든 본문이 화면에 서지 않게 합니다."""

    unavailable: bool = False
    """다시 불러도 안 바뀌는 실패입니다(이 환경에 그 색인·검색이 없음). 탐색 agent 는 이것을 연속 실패로
    세지 않고, 같은 도구를 다시 부르면 실행하지 않고 이미 알렸다고 답합니다."""

    def as_tool_return(self) -> tuple[str, "ToolResult"]:
        return self.text, self

    @classmethod
    def from_artifact(cls, artifact: Any) -> "ToolResult | None":
        """`ToolMessage.artifact`를 읽습니다. 우리 것이 아니면 `None`입니다.

        `isinstance`만 보면 안 됩니다. checkpoint 직렬화가 dataclass를 dict로
        바꿔 놓아서, 재개된 대화에서는 dict로 돌아옵니다.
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
    """다시 불러도 안 바뀌는 실패입니다. 바깥이 잠깐 답하지 않은 실패는 `failed_with` 입니다."""
    return ToolResult(text=text, failed=True, unavailable=True).as_tool_return()

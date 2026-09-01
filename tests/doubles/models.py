"""구조화 출력을 내는 모델 대역.

섹션 노드는 모델을 `section.structured`로 감싼 뒤 그것을 부릅니다. **둘 다 흉내 내야 합니다** — 감싸는 메서드가 없으면 그래프를 세우는 자리에서
터지고, 응답이 그 모양의 dict가 아니면 파싱 실패로 올라갑니다.
"""

from collections.abc import Sequence
from typing import Any, Self

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

from heymoa.infrastructure.agent.analysis.section import SectionItems

__all__ = ["Structured", "StructuredChatModel", "reply"]


class _Raw:
    """토큰 사용량이 실려 오는 원본 메시지 자리입니다."""

    def __init__(self, usage: dict[str, Any] | None, response_id: str | None = None) -> None:
        self.usage_metadata = usage
        self.id = response_id


def reply(
    *contents: str,
    evidence: Sequence[int] = (),
    usage: dict[str, Any] | None = None,
    response_id: str | None = None,
) -> dict[str, Any]:
    """`include_raw=True`가 내는 응답입니다. `evidence`는 모든 항목이 같이 씁니다."""
    return {
        "raw": _Raw(usage, response_id),
        "parsed": SectionItems(
            items=[
                {"content": content, "evidence": list(evidence), "source_candidates": []}
                for content in contents
            ]
        ),
        "parsing_error": None,
    }


class Structured:
    """감싸달라는 요청을 자기 자신으로 받습니다. 노드는 돌려받은 것을 다시 부릅니다.

    자기 `ainvoke`가 이미 응답 dict를 내는 대역이 씁니다.
    """

    def bind(self, **kwargs: object) -> "Structured":
        """`prompt_cache_key` 를 payload 에 싣기 위해 실제 모델이 받는 호출입니다.
        더블은 값을 기록만 하고 그대로 자신을 돌려줍니다."""
        self.bound = {**getattr(self, "bound", {}), **kwargs}
        return self

    def with_structured_output(self, schema: object, **kwargs: object) -> Self:
        return self


class _Fixed:
    """무엇을 묻든 같은 응답을 내는 구조화 출력입니다."""

    def __init__(self, response: dict[str, Any]) -> None:
        self._response = response

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        return self._response


class StructuredChatModel(GenericFakeChatModel):
    """채팅은 대본대로 답하고, 구조화 출력에는 항목 하나를 냅니다.

    분석 그래프를 실제로 태우는 테스트가 씁니다. `GenericFakeChatModel`은
    `with_structured_output`을 아예 안 갖고 있어서 그래프를 세우는 자리에서 터집니다.
    """

    def with_structured_output(self, schema: object, **kwargs: Any) -> Any:
        return _Fixed(reply("이번 회의는 배포 개선을 다뤘다"))

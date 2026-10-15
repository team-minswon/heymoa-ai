"""모델이 실제로 본 것만 채점 근거로 뽑습니다.

**대역 응답에서 잡지 않는 이유**는 그 값이 모델에게 가기까지 변환이 더 있기 때문입니다 —
목록 포맷, 전사 자르기. 그것을 손으로 재현하면 변환이 하나 늘 때마다 어긋납니다.
실제로 정상 답이 오탐 실패하고 환각이 통과한 적이 있습니다 (APP-179).

도구 결과든 주입된 컨텍스트든 모델에게 가려면 반드시 모델 입력을 지납니다. 거기서 잡습니다.
"""

from collections.abc import Callable, Iterator
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import SystemMessage, ToolMessage

__all__ = ["EvidenceCallback"]

Capture = Callable[[str], None]
"""모델에게 흘러간 근거 한 조각을 기록합니다. 중복 제거·순서 유지는 호출부가 맡습니다."""


def _evidence_texts(model_input: Any) -> Iterator[str]:
    """모델 입력에서 근거가 될 것만 냅니다.

    **유저 메시지와 모델 자기 답은 뺍니다** — 질문은 채점 대상이고 답은 산출물입니다.
    근거로 세면 자기 답으로 자기를 정당화하게 됩니다.

    **맨 앞 지시문(`Stable`)도 뺍니다.** `call_linked` 가 지시문을 늘 첫 메시지로 싣습니다.
    지시문의 합성 예시를 근거로 세면 지어낸 답이 근거 있는 답으로 채점됩니다.
    """
    messages = (
        model_input if isinstance(model_input, list) else getattr(model_input, "messages", [])
    )
    for message in messages[1:]:
        if isinstance(message, SystemMessage | ToolMessage):
            yield str(message.content)


class EvidenceCallback(BaseCallbackHandler):
    """**모델이 실제로 받은 메시지**를 근거로 기록합니다.

    모델을 감싸지 않고 콜백으로 붙습니다. 감싸면 어느 내부 경로가 불리는지 흉내 내야 합니다.
    """

    def __init__(self, capture: Capture) -> None:
        super().__init__()
        self._capture = capture

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[Any]], **kwargs: Any
    ) -> None:
        for batch in messages:
            for text in _evidence_texts(batch):
                self._capture(text)

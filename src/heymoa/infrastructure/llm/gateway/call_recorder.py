"""모델 클라이언트에 붙는 콜백입니다. 호출 시작에 라벨을 받아 두고 끝·오류에서 관측에 넘깁니다."""

import asyncio
from collections import OrderedDict
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from heymoa.infrastructure.llm.gateway.cost_tap import CostLedger
from heymoa.infrastructure.observability.model.calls import (
    ModelCall,
    ModelCallLabels,
    ModelCallObserver,
)

__all__ = ["ModelCallRecorder"]

NO_PROMPT = "none"
"""지시문 묶음에 없는 지시로 부른 호출의 이름입니다."""

_PENDING_CAPACITY = 1024
"""시작만 받고 끝·오류를 못 받은 호출을 들고 있는 상한입니다. 넘으면 가장 오래된 것부터 span 만 닫고 버립니다."""

_VERSION_LABEL_LENGTH = 12
"""버전 라벨로 쓰는 `sha256:` 뒤 앞자리 수입니다."""


class ModelCallRecorder(BaseCallbackHandler):
    run_inline = True
    """콜백을 이벤트 루프에서 바로 부릅니다."""

    def __init__(self, observer: ModelCallObserver, ledger: CostLedger | None = None) -> None:
        """Args:
        ledger: 게이트웨이 transport 가 채우는 실비입니다. 없으면 비용을 세지 않습니다.
        """
        self._observer = observer
        self._ledger = ledger
        self._started: OrderedDict[UUID, ModelCall] = OrderedDict()

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        given = metadata or {}
        version = str(given.get("prompt_version") or "")
        while len(self._started) >= _PENDING_CAPACITY:
            self._started.popitem(last=False)[1].abandon()
        labels = ModelCallLabels(
            prompt=str(given.get("prompt") or NO_PROMPT),
            prompt_version=version.removeprefix("sha256:")[:_VERSION_LABEL_LENGTH] or NO_PROMPT,
            model=str(given.get("ls_model_name") or "unknown"),
        )
        self._started[run_id] = self._observer.start_call(labels)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        call = self._started.pop(run_id, None)
        if call is not None:
            call.finish(_usage_of(response), self._take_cost(response))

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        call = self._started.pop(run_id, None)
        if call is None:
            return
        if isinstance(error, asyncio.CancelledError):
            call.cancel()
        else:
            call.fail(type(error).__name__)

    def _take_cost(self, response: LLMResult) -> float | None:
        message = _message_of(response)
        response_id = message.response_metadata.get("id") if message is not None else None
        if self._ledger is None or not isinstance(response_id, str):
            return None
        return self._ledger.take_cost(response_id)


def _message_of(response: LLMResult) -> BaseMessage | None:
    first = response.generations[0] if response.generations else []
    return first[0].message if first and isinstance(first[0], ChatGeneration) else None


def _usage_of(response: LLMResult) -> dict[str, Any] | None:
    message = _message_of(response)
    usage = getattr(message, "usage_metadata", None)
    return dict(usage) if usage else None

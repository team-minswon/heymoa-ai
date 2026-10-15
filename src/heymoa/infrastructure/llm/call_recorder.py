"""모델 클라이언트에 붙는 콜백입니다. 호출의 시작에서 라벨을 받아 두고 끝·오류에서 관측에 넘깁니다.

클라이언트를 만드는 자리(`ModelRegistry`)에 붙으므로 lane 이 콜백을 넘기지 않는 호출까지 빠짐없이 셉니다.
콜백의 예외는 LangChain 이 경고로 남기고 삼킵니다. 호출 결과는 그대로 돌아갑니다.
"""

from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from heymoa.infrastructure.observability.model_calls import ModelCallLabels, ModelCallObserver

__all__ = ["ModelCallRecorder"]

NO_PROMPT = "none"
"""`prompts.yml` 에 없는 지시로 부른 호출입니다. 코드가 그 자리에서 만든 지시는 본문이 매번 달라 버전을 달지 않습니다."""

_VERSION_LABEL_LENGTH = 12
"""버전 라벨은 `sha256:` 뒤 앞 12자입니다. 같은 이름 안에서만 가르면 되므로 짧아도 충돌하지 않습니다."""


class ModelCallRecorder(BaseCallbackHandler):
    run_inline = True
    """루프에서 바로 부릅니다. 스레드로 넘기면 라벨 맵을 여러 스레드가 만집니다."""

    def __init__(self, observer: ModelCallObserver) -> None:
        self._observer = observer
        self._started: dict[UUID, ModelCallLabels] = {}
        """끝이나 오류에서 꺼냅니다. 둘 중 하나는 반드시 오므로 쌓이지 않습니다."""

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
        self._started[run_id] = ModelCallLabels(
            prompt=str(given.get("prompt") or NO_PROMPT),
            prompt_version=version.removeprefix("sha256:")[:_VERSION_LABEL_LENGTH] or NO_PROMPT,
            model=str(given.get("ls_model_name") or "unknown"),
        )

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        labels = self._started.pop(run_id, None)
        if labels is not None:
            self._observer.report_call(labels, _usage_of(response))

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        labels = self._started.pop(run_id, None)
        if labels is not None:
            self._observer.report_failure(labels)


def _usage_of(response: LLMResult) -> dict[str, Any] | None:
    first = response.generations[0] if response.generations else []
    if first and isinstance(first[0], ChatGeneration):
        usage = getattr(first[0].message, "usage_metadata", None)
        return dict(usage) if usage else None
    return None

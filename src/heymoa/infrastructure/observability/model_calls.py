"""모델 호출 하나마다 호출 수와 토큰을 프롬프트 이름·버전으로 셉니다.

라벨은 카운터에만 답니다. 지연 히스토그램에 달면 버킷 수만큼 시계열이 곱해집니다. 호출의 시작과 끝을
받는 쪽은 `llm/call_recorder.py` 이고, 여기는 받은 값을 그리기만 합니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.metrics import Meter

from heymoa.infrastructure.llm.usage import normalize

__all__ = ["ModelCallLabels", "ModelCallObserver"]


@dataclass(frozen=True, slots=True)
class ModelCallLabels:
    prompt: str
    prompt_version: str
    model: str

    def as_attributes(self) -> dict[str, str]:
        return {"prompt": self.prompt, "prompt_version": self.prompt_version, "model": self.model}


class ModelCallObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.model.call")
        self._tokens = selected.create_counter("heymoa.model.tokens")
        self._cost = selected.create_counter("heymoa.model.cost", unit="USD")

    def report_call(
        self, labels: ModelCallLabels, usage: Mapping[str, Any] | None, cost: float | None
    ) -> None:
        """끝난 호출입니다. 사용량은 게이트웨이·LangChain 어느 모양이든 받습니다.

        실비를 못 받은 호출은 비용을 올리지 않습니다. 0 으로 세면 공짜로 읽힙니다.
        """
        base = labels.as_attributes()
        if cost is not None:
            self._cost.add(cost, base)
        self._calls.add(1, {**base, "outcome": "ok", "error_type": "none"})
        counted = normalize(usage)
        tokens = {
            "input": counted.input_tokens,
            "cache_read": counted.cache_read_tokens,
            "cache_write": counted.cache_write_tokens,
            "output": counted.output_tokens,
            "reasoning": counted.reasoning_tokens,
        }
        for kind, count in tokens.items():
            if count:
                self._tokens.add(count, {**base, "kind": kind})
        _add_span_event(base, tokens)

    def report_failure(self, labels: ModelCallLabels, error_type: str) -> None:
        self._calls.add(1, {**labels.as_attributes(), "outcome": "error", "error_type": error_type})

    def report_cancel(self, labels: ModelCallLabels) -> None:
        """취소는 성공도 실패도 아닙니다. 실패로 세면 배포 종료가 게이트웨이 장애처럼 보입니다."""
        self._calls.add(1, {**labels.as_attributes(), "outcome": "cancelled", "error_type": "none"})


def _add_span_event(labels: Mapping[str, str], tokens: Mapping[str, int]) -> None:
    """지금 떠 있는 span 에 호출 하나를 사건으로 남깁니다. 본문은 싣지 않습니다.

    한 span 아래 호출이 여럿이라 속성으로 덮어쓰지 않고 사건으로 쌓습니다.
    """
    span = trace.get_current_span()
    if span.is_recording():
        span.add_event(
            "model_call",
            {
                **{f"heymoa.{k}": v for k, v in labels.items()},
                **{f"heymoa.tokens.{k}": v for k, v in tokens.items()},
            },
        )

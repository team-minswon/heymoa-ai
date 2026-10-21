"""모델 호출 하나마다 호출 수·토큰·실비를 프롬프트 이름·모델로 세고, 호출마다 span 하나를 남깁니다.

라벨은 카운터에만 답니다. 지연 히스토그램에 달면 버킷 수만큼 시계열이 곱해집니다. 호출의 시작과 끝을
받는 쪽은 `llm/call_recorder.py` 이고, 여기는 받은 값을 그리기만 합니다.

span 은 떠 있는 것에 기대지 않고 호출 시작에서 직접 엽니다. 백그라운드 lane 의 호출에는 떠 있는 span 이 없고,
httpx 자동 계측 span 은 응답 헤더를 받는 순간 끝납니다. 본문은 싣지 않습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Meter
from opentelemetry.trace import Span, Status, StatusCode, Tracer

from heymoa.infrastructure.llm.usage import normalize

__all__ = ["ModelCall", "ModelCallLabels", "ModelCallObserver"]


@dataclass(frozen=True, slots=True)
class ModelCallLabels:
    prompt: str
    prompt_version: str
    model: str

    def as_attributes(self) -> dict[str, str]:
        """지표 라벨입니다. 버전은 배포마다 바뀌어 시계열을 늘리므로 span 에만 답니다."""
        return {"prompt": self.prompt, "model": self.model}

    def as_span_attributes(self) -> dict[str, str]:
        return {**self.as_attributes(), "prompt_version": self.prompt_version}


class ModelCallObserver:
    def __init__(self, meter: Meter | None = None, tracer: Tracer | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.model.call")
        self._tokens = selected.create_counter("heymoa.model.tokens")
        self._cost = selected.create_counter("heymoa.model.cost", unit="USD")
        self._tracer = tracer or trace.get_tracer(__name__)

    def start_call(self, labels: ModelCallLabels) -> "ModelCall":
        """호출 하나를 엽니다. 떠 있는 span 이 있으면 그 아래, 없으면 뿌리로 남습니다."""
        span = self._tracer.start_span(
            "model_call",
            attributes={f"heymoa.{k}": v for k, v in labels.as_span_attributes().items()},
        )
        return ModelCall(labels, span, self._calls, self._tokens, self._cost)


@dataclass(slots=True)
class ModelCall:
    """열린 호출 하나입니다. 끝·실패·취소·포기 가운데 하나로 닫습니다. 두 번 닫아도 한 번만 셉니다."""

    labels: ModelCallLabels
    span: Span
    _calls: Counter
    _tokens: Counter
    _cost: Counter
    _closed: bool = False

    def finish(self, usage: Mapping[str, Any] | None, cost: float | None) -> None:
        """끝난 호출입니다. 실비를 못 받은 호출은 비용을 올리지 않습니다. 0 으로 세면 공짜로 읽힙니다."""
        if not self._close():
            return
        base = self.labels.as_attributes()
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
        if cost is not None:
            self._cost.add(cost, base)
        self._calls.add(1, {**base, "outcome": "ok", "error_type": "none"})
        self.span.set_attributes({f"heymoa.tokens.{k}": v for k, v in tokens.items()})
        self.span.end()

    def fail(self, error_type: str) -> None:
        if not self._close():
            return
        self._calls.add(
            1, {**self.labels.as_attributes(), "outcome": "error", "error_type": error_type}
        )
        self.span.set_status(Status(StatusCode.ERROR, error_type))
        self.span.end()

    def cancel(self) -> None:
        """취소는 성공도 실패도 아닙니다. 실패로 세면 배포 종료가 게이트웨이 장애처럼 보입니다."""
        if not self._close():
            return
        self._calls.add(
            1, {**self.labels.as_attributes(), "outcome": "cancelled", "error_type": "none"}
        )
        self.span.set_attribute("heymoa.outcome", "cancelled")
        self.span.end()

    def abandon(self) -> None:
        """끝 소식을 못 받은 채 버리는 호출입니다. 세지 않고 span 만 닫습니다."""
        if self._close():
            self.span.set_attribute("heymoa.outcome", "unknown")
            self.span.end()

    def _close(self) -> bool:
        if self._closed:
            return False
        self._closed = True
        return True

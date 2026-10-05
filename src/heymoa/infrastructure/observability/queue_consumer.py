from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["QueueConsumerObserver"]


class QueueConsumerObserver:
    """큐 메시지가 어떻게 끝났는지와 처리 시간을 셉니다.

    `outcome` 은 지웠나(`deleted`)·남겼나(`kept`)·곧바로 되돌렸나(`returned`)·지우려다 못 지웠나
    (`delete_failed`)이고, `reason` 은 그렇게 된 까닭입니다. 회의 분석 큐에서 `deleted`·`handled` 가
    결과를 server 에 전달한 건수입니다 — 영역 지표(`heymoa.meeting_analysis.region`)는 생성만 셉니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._messages = meter.create_counter("heymoa.queue.message")
        self._duration = meter.create_histogram("heymoa.queue.message.duration", unit="s")
        self._receive_failures = meter.create_counter("heymoa.queue.receive_failure")
        self._handler_failures = meter.create_counter("heymoa.queue.handler_failure")
        self._extend_failures = meter.create_counter("heymoa.queue.extend_failure")

    def register_queue(self, queue: str) -> None:
        """드문 사건의 계열을 0 으로 먼저 만듭니다. 첫 사건 때 생기면 `increase()` 가 그 표본을 놓칩니다."""
        self._messages.add(0, {"queue": queue, "outcome": "kept", "reason": "busy"})
        self._extend_failures.add(0, {"queue": queue})

    def report_extend_failure(self, queue: str) -> None:
        """가시성 연장 호출이 실패하거나 시한을 넘긴 횟수입니다. 연속이면 메시지가 다시 보입니다."""
        self._extend_failures.add(1, {"queue": queue})

    def report_message(self, queue: str, outcome: str, reason: str) -> None:
        self._messages.add(1, {"queue": queue, "outcome": outcome, "reason": reason})

    def report_duration(self, queue: str, seconds: float) -> None:
        self._duration.record(seconds, {"queue": queue})

    def report_receive_failure(self, queue: str, error_type: str) -> None:
        self._receive_failures.add(1, {"queue": queue, "error_type": error_type})

    def report_handler_failure(self, queue: str, error_type: str) -> None:
        """처리기가 예외로 끝나 남긴 메시지입니다. 메시지 지표의 `kept`·`failed` 를 오류 유형으로 가릅니다."""
        self._handler_failures.add(1, {"queue": queue, "error_type": error_type})

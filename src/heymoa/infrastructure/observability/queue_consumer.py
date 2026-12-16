from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["QueueConsumerObserver"]


class QueueConsumerObserver:
    """큐 메시지가 어떻게 끝났는지와 처리 시간을 셉니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._messages = meter.create_counter("heymoa.queue.message")
        self._duration = meter.create_histogram("heymoa.queue.message.duration", unit="s")
        self._receive_failures = meter.create_counter("heymoa.queue.receive_failure")
        self._handler_failures = meter.create_counter("heymoa.queue.handler_failure")
        self._extend_failures = meter.create_counter("heymoa.queue.extend_failure")

    def register_queue(self, queue: str) -> None:
        """큐의 드문 사건 계열을 0으로 미리 만듭니다."""
        self._messages.add(0, {"queue": queue, "outcome": "kept", "reason": "busy"})
        self._extend_failures.add(0, {"queue": queue})

    def report_extend_failure(self, queue: str) -> None:
        """가시성 연장이 실패하거나 시한을 넘긴 횟수를 셉니다."""
        self._extend_failures.add(1, {"queue": queue})

    def report_message(self, queue: str, outcome: str, reason: str) -> None:
        """메시지가 끝난 방식을 셉니다.

        Args:
            queue: 큐 이름입니다.
            outcome: `deleted`·`kept`·`returned`·`delete_failed` 중 하나입니다.
            reason: 그렇게 끝난 까닭입니다.
        """
        self._messages.add(1, {"queue": queue, "outcome": outcome, "reason": reason})

    def report_duration(self, queue: str, seconds: float) -> None:
        self._duration.record(seconds, {"queue": queue})

    def report_receive_failure(self, queue: str, error_type: str) -> None:
        self._receive_failures.add(1, {"queue": queue, "error_type": error_type})

    def report_handler_failure(self, queue: str, error_type: str) -> None:
        """처리기가 예외로 끝나 남긴 메시지를 오류 유형별로 셉니다."""
        self._handler_failures.add(1, {"queue": queue, "error_type": error_type})

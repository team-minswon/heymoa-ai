"""받은 SQS 메시지를 되돌리고 지우고 가시성을 늘립니다."""

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import anyio

from heymoa.application.policies.runtime import AnalysisQueuePolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver

__all__ = ["MAX_MESSAGES", "WAIT_SECONDS", "QueueMessages", "log_return_failure", "request_id"]

logger = logging.getLogger(__name__)

WAIT_SECONDS = 20
MAX_MESSAGES = 1
"""한 번에 하나만 받습니다. 여럿을 받아 차례로 돌면 뒤 메시지의 가시성이 처리 중에 끝납니다."""
RETURN_TIMEOUT_SECONDS = 3.0


class QueueMessages:
    """비동기 SQS 클라이언트 하나로 큐 하나의 메시지를 다룹니다."""

    def __init__(
        self,
        client: Any,
        queue_name: str,
        *,
        observer: QueueConsumerObserver,
        sleep: Callable[[float], Awaitable[None]],
        monotonic: Callable[[], float],
    ) -> None:
        self._client = client
        self._queue_name = queue_name
        self._observer = observer
        self._sleep = sleep
        self._monotonic = monotonic
        self._queue_url: str | None = None

    async def find_queue_url(self) -> str:
        """큐 URL 을 찾습니다. 한 번 찾으면 다시 묻지 않습니다."""
        if self._queue_url is None:
            response = await self._client.get_queue_url(QueueName=self._queue_name)
            self._queue_url = str(response["QueueUrl"])
        return self._queue_url

    async def receive_messages(self, queue_url: str) -> list[Mapping[str, Any]]:
        """long poll 로 메시지를 받습니다. 받기 실패는 그대로 올립니다."""
        response = await self._client.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=MAX_MESSAGES,
            WaitTimeSeconds=WAIT_SECONDS,
            AttributeNames=["ApproximateReceiveCount"],
        )
        return list(response.get("Messages", ()))

    async def return_now(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        """받은 메시지를 곧바로 다시 보이게 합니다. 꺼지는 중에도 취소되지 않고, `RETURN_TIMEOUT_SECONDS` 안에 끝나지 않으면 기다리지 않습니다."""
        returned = False
        with anyio.CancelScope(shield=True), anyio.move_on_after(RETURN_TIMEOUT_SECONDS) as scope:
            try:
                await self._client.change_message_visibility(
                    QueueUrl=queue_url,
                    ReceiptHandle=message["ReceiptHandle"],
                    VisibilityTimeout=0,
                )
                returned = True
            except Exception as error:  # noqa: BLE001
                log_return_failure(message, error)
        if scope.cancelled_caught:
            logger.warning(
                "큐 메시지를 되돌리다 시간을 넘겨 가시성 만료를 기다립니다: message_id=%s",
                message.get("MessageId"),
            )
        self.report_return(returned, reason)

    def report_return(self, returned: bool, reason: str) -> None:
        """되돌리기 결과를 올립니다."""
        self.report_message("returned" if returned else "return_failed", reason)

    async def delete(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        """메시지를 지웁니다. 못 지우면 다시 받을 뿐입니다."""
        try:
            await self._client.delete_message(
                QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"]
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "처리한 큐 메시지를 못 지웠습니다: message_id=%s error_type=%s %s",
                message.get("MessageId"),
                type(error).__name__,
                failure_where(error),
            )
            self.report_message("delete_failed", reason)
            return
        self.report_message("deleted", reason)

    async def delete_now(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        """꺼지는 중에도 취소되지 않고 `RETURN_TIMEOUT_SECONDS` 안에서 메시지를 지웁니다."""
        with anyio.CancelScope(shield=True), anyio.move_on_after(RETURN_TIMEOUT_SECONDS) as scope:
            await self.delete(queue_url, message, reason)
        if scope.cancelled_caught:
            logger.warning(
                "처리한 큐 메시지를 지우다 시간을 넘겨 한 번 더 받을 수 있습니다: message_id=%s",
                message.get("MessageId"),
            )
            self.report_message("delete_failed", reason)

    async def keep_invisible(
        self, queue_url: str, message: Mapping[str, Any], policy: AnalysisQueuePolicy
    ) -> None:
        """도는 동안 메시지의 가시성 기한을 주기마다 늘립니다.

        연속 실패가 `extend_failures_before_alert` 에 이르면 ERROR 를 한 번 내고 계속 돕니다.
        """
        failures = 0
        wait = policy.extend_every_seconds
        while True:
            await self._sleep(wait)
            started = self._monotonic()
            try:
                with anyio.fail_after(policy.call_timeout_seconds):
                    await self._client.change_message_visibility(
                        QueueUrl=queue_url,
                        ReceiptHandle=message["ReceiptHandle"],
                        VisibilityTimeout=policy.visibility_seconds,
                    )
            except Exception as error:  # noqa: BLE001
                failures += 1
                self._report_extend_failure(message, error, failures, policy)
            else:
                failures = 0
            wait = max(0.0, policy.extend_every_seconds - (self._monotonic() - started))

    def _report_extend_failure(
        self,
        message: Mapping[str, Any],
        error: Exception,
        failures: int,
        policy: AnalysisQueuePolicy,
    ) -> None:
        self._observer.report_extend_failure(self._queue_name)
        logger.warning(
            "큐 메시지 가시성을 못 늘렸습니다: message_id=%s error_type=%s %s",
            message.get("MessageId"),
            type(error).__name__,
            failure_where(error),
        )
        if failures == policy.extend_failures_before_alert:
            logger.error(
                "큐 메시지 가시성 연장이 %d회 연속 실패해 메시지가 곧 다시 보입니다: "
                "queue=%s message_id=%s request_id=%s",
                failures,
                self._queue_name,
                message.get("MessageId"),
                request_id(message),
            )

    def report_message(self, outcome: str, reason: str) -> None:
        """메시지를 어떻게 끝냈는지 올립니다."""
        self._observer.report_message(self._queue_name, outcome, reason)


def log_return_failure(message: Mapping[str, Any], error: Exception) -> None:
    """메시지를 곧바로 되돌리지 못한 것을 남깁니다."""
    logger.warning(
        "큐 메시지를 곧바로 되돌리지 못했습니다: message_id=%s error_type=%s %s",
        message.get("MessageId"),
        type(error).__name__,
        failure_where(error),
    )


def request_id(message: Mapping[str, Any]) -> str | None:
    """메시지 본문에서 요청 ID 만 꺼냅니다."""
    try:
        return str(json.loads(message["Body"])["payload"]["requestId"])
    except (ValueError, KeyError, TypeError):
        return None

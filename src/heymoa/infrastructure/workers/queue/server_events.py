"""heymoa-server 사건 큐 하나를 소비합니다. 무엇을 할지는 `eventType` 별 처리기가 정합니다.

처리에 성공한 메시지와 모르는 `eventType` 의 메시지만 지웁니다.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from typing import Any

import anyio

from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.workers.queue.dispatch import DELETABLE, Handler, MessageDispatcher
from heymoa.infrastructure.workers.queue.messages import (
    MAX_MESSAGES,
    WAIT_SECONDS,
    QueueMessages,
    log_return_failure,
)
from heymoa.infrastructure.workers.queue.receive_health import ReceiveHealth
from heymoa.infrastructure.workers.queue.threaded_client import (
    Receipt,
    ThreadedSqsClient,
    in_daemon_thread,
)

__all__ = ["SqsConsumer"]


class SqsConsumer:
    def __init__(
        self,
        client: Any,
        queue_name: str,
        handlers: Mapping[str, Handler],
        *,
        observer: QueueConsumerObserver,
        retry_seconds: float = 5.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """SQS 큐 하나의 소비자를 만듭니다.

        Args:
            client: 동기 boto3 SQS 클라이언트입니다.
        """
        self._client = client
        self._messages = QueueMessages(
            ThreadedSqsClient(client),
            queue_name,
            observer=observer,
            sleep=sleep,
            monotonic=monotonic,
        )
        self._dispatcher = MessageDispatcher(handlers, queue_name=queue_name, observer=observer)
        self._health = ReceiveHealth(queue_name, observer=observer, monotonic=monotonic)
        self._observer = observer
        self._queue_name = queue_name
        self._retry_seconds = retry_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._stopped = False
        self._receiving: anyio.CancelScope | None = None

    def is_stopped(self) -> bool:
        """`stop_intake()` 를 불렀는지 돌려줍니다."""
        return self._stopped

    def stop_intake(self) -> None:
        """새 메시지를 더 받지 않습니다.

        받던 long poll 에 늦게 온 메시지는 곧바로 되돌리고, 처리 중인 메시지는 그대로 둡니다.
        """
        self._stopped = True
        if self._receiving is not None:
            self._receiving.cancel()

    async def run(self) -> None:
        """취소될 때까지 돕니다. 기동에서 큐를 못 찾았으면 여기서 다시 찾습니다."""
        while not self._stopped:
            try:
                await self.poll(await self._messages.find_queue_url())
            except Exception as error:  # noqa: BLE001
                self._health.report_failure(error)
                await self._sleep(self._retry_seconds)
            else:
                self._health.report_recovery()

    async def poll(self, queue_url: str) -> None:
        for message in await self._receive(queue_url):
            started = self._monotonic()
            verdict = await self._dispatcher.handle(message)
            self._observer.report_duration(self._queue_name, self._monotonic() - started)
            if verdict in DELETABLE:
                await self._messages.delete(queue_url, message, verdict)
            else:
                self._messages.report_message("kept", verdict)

    async def _receive(self, queue_url: str) -> list[Mapping[str, Any]]:
        """메시지를 받습니다.

        Returns:
            `stop_intake()` 뒤에는 빈 목록입니다.
        """
        receipt = Receipt()
        with anyio.CancelScope() as self._receiving:
            if self._stopped:
                return []
            try:
                return await in_daemon_thread(partial(self._receive_now, queue_url, receipt))
            except asyncio.CancelledError:
                for message in receipt.abandon():
                    await self._messages.return_now(queue_url, message, "abandoned")
                raise
        return []

    def _receive_now(self, queue_url: str, receipt: Receipt) -> list[Mapping[str, Any]]:
        response = self._client.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=MAX_MESSAGES,
            WaitTimeSeconds=WAIT_SECONDS,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages: list[Mapping[str, Any]] = list(response.get("Messages", ()))
        if receipt.hand_over(messages):
            return messages
        for message in messages:
            self._messages.report_return(self._return_sync(queue_url, message), "abandoned")
        return []

    def _return_sync(self, queue_url: str, message: Mapping[str, Any]) -> bool:
        try:
            self._client.change_message_visibility(
                QueueUrl=queue_url,
                ReceiptHandle=message["ReceiptHandle"],
                VisibilityTimeout=0,
            )
        except Exception as error:  # noqa: BLE001
            log_return_failure(message, error)
            return False
        return True

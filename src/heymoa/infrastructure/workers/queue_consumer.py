"""SQS 큐 하나를 소비하는 바닥입니다. 무엇을 하는지는 `eventType` 별 처리기가 정합니다.

봉투는 server 아웃박스의 `OutboxMessage` JSON 본문입니다 — `{eventId, eventType, aggregateId,
payload}`. Standard 큐라 중복 수신이 정상이고, 처리기가 두 번 받아도 같아야 합니다.

**처리에 성공한 메시지만 지웁니다.** 실패는 visibility 가 지나 다시 오고, 큐의 maxReceive 를
넘기면 DLQ 로 갑니다. 모르는 `eventType` 만 지웁니다 — 받을 처리기가 없어 몇 번을 다시 받아도
같고, DLQ 를 채우면 진짜 실패가 묻힙니다.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import anyio
from anyio.abc import TaskGroup, TaskStatus

from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.services.limited_single_flight import LimitedSingleFlight

__all__ = ["AnalysisQueueConsumer", "Handler", "SqsConsumer"]

logger = logging.getLogger(__name__)

type Handler = Callable[[Mapping[str, Any]], Awaitable[bool | None]]
"""`False` 를 돌려주면 실패로 세지 않고 남깁니다 — 같은 일을 다른 쪽이 쥐고 있을 때입니다."""

type AnalysisHandler = Callable[[Mapping[str, Any], SingleFlight], Awaitable[bool]]

WAIT_SECONDS = 20
MAX_MESSAGES = 10


class SqsConsumer:
    def __init__(
        self,
        client: Any,
        queue_name: str,
        handlers: Mapping[str, Handler],
        *,
        retry_seconds: float = 5.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """`client` 는 boto3 SQS 클라이언트입니다. 동기라 호출마다 스레드로 넘깁니다."""
        self._client = client
        self._queue_name = queue_name
        self._handlers = handlers
        self._retry_seconds = retry_seconds
        self._sleep = sleep
        self._failing: str | None = None

    async def run(self) -> None:
        """취소될 때까지 돕니다. 기동에서 큐를 못 찾아도 앱은 뜨고 여기서 다시 찾습니다.

        **빈 큐에서 바쁘게 돌지 않는 것은 long poll 덕입니다.** 실패는 즉시 돌아오니 쉬어 갑니다.
        """
        queue_url: str | None = None
        while True:
            try:
                if queue_url is None:
                    queue_url = await self._queue_url()
                await self.poll(queue_url)
            except Exception as error:  # noqa: BLE001
                self._report_failure(error)
                await self._sleep(self._retry_seconds)
            else:
                self._report_recovery()

    async def poll(self, queue_url: str) -> None:
        response = await asyncio.to_thread(
            self._client.receive_message,
            QueueUrl=queue_url,
            MaxNumberOfMessages=MAX_MESSAGES,
            WaitTimeSeconds=WAIT_SECONDS,
        )
        for message in response.get("Messages", ()):
            if await self._handle(message):
                await self._delete(queue_url, message)

    async def _queue_url(self) -> str:
        response = await asyncio.to_thread(self._client.get_queue_url, QueueName=self._queue_name)
        return str(response["QueueUrl"])

    async def _handle(
        self, message: Mapping[str, Any], handlers: Mapping[str, Handler] | None = None
    ) -> bool:
        """지워도 되면 참입니다."""
        message_id = message.get("MessageId")
        try:
            envelope = json.loads(message["Body"])
            event_type = envelope["eventType"]
            payload = envelope["payload"]
        except (ValueError, KeyError, TypeError) as error:
            logger.warning(
                "큐 메시지 봉투를 못 읽어 남깁니다: message_id=%s error_type=%s",
                message_id,
                type(error).__name__,
            )
            return False
        handler = (handlers or self._handlers).get(event_type)
        if handler is None:
            logger.warning(
                "처리기가 없는 eventType 이라 지웁니다: event_type=%s event_id=%s",
                event_type,
                envelope.get("eventId"),
            )
            return True
        try:
            done = await handler(payload)
        except Exception as error:  # noqa: BLE001 — 남겨 두면 재배달되고 끝내 DLQ 로 갑니다
            logger.warning(
                "큐 메시지 처리에 실패해 남깁니다: event_type=%s event_id=%s error_type=%s",
                event_type,
                envelope.get("eventId"),
                type(error).__name__,
            )
            return False
        if done is False:
            logger.info(
                "다른 쪽이 처리 중이라 남깁니다: event_type=%s event_id=%s",
                event_type,
                envelope.get("eventId"),
            )
            return False
        return True

    async def _delete(self, queue_url: str, message: Mapping[str, Any]) -> None:
        """못 지우면 한 번 더 받을 뿐입니다. 처리기가 두 번 받아도 같습니다."""
        try:
            await asyncio.to_thread(
                self._client.delete_message,
                QueueUrl=queue_url,
                ReceiptHandle=message["ReceiptHandle"],
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "처리한 큐 메시지를 못 지웠습니다: message_id=%s error_type=%s",
                message.get("MessageId"),
                type(error).__name__,
            )

    def _report_failure(self, error: Exception) -> None:
        """같은 실패는 처음 한 번만 올립니다. 큐가 내려가 있으면 5초마다 같은 줄입니다."""
        error_type = type(error).__name__
        level = logging.DEBUG if self._failing == error_type else logging.WARNING
        self._failing = error_type
        logger.log(
            level,
            "큐 수신에 실패했습니다: queue=%s error_type=%s",
            self._queue_name,
            error_type,
        )

    def _report_recovery(self) -> None:
        if self._failing is None:
            return
        logger.warning(
            "큐 수신이 회복했습니다: queue=%s error_type=%s", self._queue_name, self._failing
        )
        self._failing = None


ANALYSIS_EVENT = "MEETING_ANALYSIS_REQUESTED"
VISIBILITY_SECONDS = 120
"""큐의 기본 가시성과 같습니다. 태스크가 죽으면 늦어도 이만큼 뒤에 다른 태스크가 받습니다."""
EXTEND_EVERY_SECONDS = 30
SHUTDOWN_CLEANUP_SECONDS = 3.0


class AnalysisQueueConsumer(SqsConsumer):
    """회의 분석 큐입니다. **자리를 잡은 뒤에만 받습니다** (APP-751).

    자리가 없으면 받지 않아 요청이 큐에서 기다립니다. 받은 메시지는 그 자리를 쥔 채 따로
    돌고, 루프는 다음 자리를 기다립니다. long poll 동안 자리 하나를 쥐고 있어 한가할 때
    HTTP 로 오는 프로젝트 분석이 쓸 수 있는 자리는 하나 적습니다.
    """

    def __init__(
        self,
        client: Any,
        queue_name: str,
        handler: AnalysisHandler,
        slots: LimitedSingleFlight,
        *,
        retry_seconds: float = 5.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__(client, queue_name, {}, retry_seconds=retry_seconds, sleep=sleep)
        self._analysis = handler
        self._slots = slots
        self._group: TaskGroup | None = None

    async def run(self) -> None:
        async with anyio.create_task_group() as group:
            self._group = group
            await super().run()

    async def poll(self, queue_url: str) -> None:
        if self._group is None:
            raise RuntimeError("run() 안에서만 받습니다")
        await self._group.start(self._take_one, queue_url)

    async def _take_one(self, queue_url: str, *, task_status: TaskStatus[None]) -> None:
        """받기 실패는 `start` 로 올라가 바닥의 재시도가 받습니다. 받은 뒤의 실패는 여기서 끝납니다."""
        async with self._slots.reserve() as running:
            response = await asyncio.to_thread(
                self._client.receive_message,
                QueueUrl=queue_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=WAIT_SECONDS,
            )
            task_status.started()
            for message in response.get("Messages", ()):
                await self._process(queue_url, message, running)

    async def _process(
        self, queue_url: str, message: Mapping[str, Any], running: SingleFlight
    ) -> None:
        handlers: dict[str, Handler] = {
            ANALYSIS_EVENT: lambda payload: self._analysis(payload, running)
        }
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(self._keep_invisible, queue_url, message)
                done = await self._handle(message, handlers)
                group.cancel_scope.cancel()
        except asyncio.CancelledError:
            await self._show_now(queue_url, message)
            raise
        if done:
            await self._delete(queue_url, message)

    async def _show_now(self, queue_url: str, message: Mapping[str, Any]) -> None:
        """우리가 꺼질 때 다른 태스크가 가시성 만료(최대 120초)를 기다리지 않고 곧바로 받게 합니다."""
        with anyio.CancelScope(shield=True), anyio.move_on_after(SHUTDOWN_CLEANUP_SECONDS):
            try:
                await asyncio.to_thread(
                    self._client.change_message_visibility,
                    QueueUrl=queue_url,
                    ReceiptHandle=message["ReceiptHandle"],
                    VisibilityTimeout=0,
                )
            except Exception as error:  # noqa: BLE001 — 못 돌리면 가시성 만료 뒤에 다시 옵니다
                logger.warning(
                    "꺼지며 큐 메시지를 되돌리지 못했습니다: message_id=%s error_type=%s",
                    message.get("MessageId"),
                    type(error).__name__,
                )

    async def _keep_invisible(self, queue_url: str, message: Mapping[str, Any]) -> None:
        """도는 동안 다른 태스크가 같은 메시지를 받지 않게 합니다. 못 늘리면 중복 수신이 잠금에 막힙니다."""
        while True:
            await self._sleep(EXTEND_EVERY_SECONDS)
            try:
                await asyncio.to_thread(
                    self._client.change_message_visibility,
                    QueueUrl=queue_url,
                    ReceiptHandle=message["ReceiptHandle"],
                    VisibilityTimeout=VISIBILITY_SECONDS,
                )
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "큐 메시지 가시성을 못 늘렸습니다: message_id=%s error_type=%s",
                    message.get("MessageId"),
                    type(error).__name__,
                )

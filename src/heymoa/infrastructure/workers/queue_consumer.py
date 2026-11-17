"""SQS 큐 하나를 소비합니다. 무엇을 할지는 `eventType` 별 처리기가 정합니다.

처리에 성공한 메시지와 모르는 `eventType` 의 메시지만 지웁니다.
"""

import asyncio
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from functools import partial
from typing import Any, Literal, Protocol

import anyio
from anyio.abc import TaskGroup

from heymoa.application.policies.runtime import AnalysisQueuePolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.workers.loop_lag import PROBE_SECONDS

__all__ = ["AnalysisQueueConsumer", "Handler", "SqsConsumer"]

logger = logging.getLogger(__name__)

type Handler = Callable[[Mapping[str, Any]], Awaitable[bool | None]]
"""`False` 를 돌려주면 실패로 세지 않고 남깁니다 — 같은 일을 다른 쪽이 쥐고 있을 때입니다."""

type AnalysisHandler = Callable[[Mapping[str, Any]], Awaitable[bool]]

WAIT_SECONDS = 20
MAX_MESSAGES = 1
"""한 번에 하나만 받습니다. 여럿을 받아 차례로 돌면 뒤 메시지의 가시성이 처리 중에 끝납니다."""
ALERT_AFTER_SECONDS = 300
"""받기가 이만큼 이어서 실패하면 ERROR 로 알립니다. 그동안 큐의 요청은 아무도 꺼내지 않습니다."""
RETURN_TIMEOUT_SECONDS = 3.0

type Verdict = Literal["handled", "unknown_event", "unreadable", "failed", "busy"]
"""처리기가 메시지를 어떻게 끝냈나입니다. 앞의 둘만 지웁니다."""
_DELETABLE: frozenset[Verdict] = frozenset({"handled", "unknown_event"})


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
        self._observer = observer
        self._queue_name = queue_name
        self._handlers = handlers
        self._retry_seconds = retry_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._failing: str | None = None
        self._failing_since: float | None = None
        self._alerted = False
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
        queue_url: str | None = None
        while not self._stopped:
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
        for message in await self._receive(queue_url, MAX_MESSAGES):
            started = self._monotonic()
            verdict = await self._handle(message)
            self._report_duration(started)
            if verdict in _DELETABLE:
                await self._delete(queue_url, message, verdict)
            else:
                self._report_message("kept", verdict)

    async def _receive(self, queue_url: str, max_messages: int) -> list[Mapping[str, Any]]:
        """메시지를 받습니다.

        Returns:
            `stop_intake()` 뒤에는 빈 목록입니다.
        """
        receipt = _Receipt()
        with anyio.CancelScope() as self._receiving:
            if self._stopped:
                return []
            try:
                return await _in_daemon_thread(
                    partial(self._receive_now, queue_url, max_messages, receipt)
                )
            except asyncio.CancelledError:
                for message in receipt.abandon():
                    await self._return_now(queue_url, message, "abandoned")
                raise
        return []

    def _receive_now(
        self, queue_url: str, max_messages: int, receipt: "_Receipt"
    ) -> list[Mapping[str, Any]]:
        response = self._client.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=WAIT_SECONDS,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages: list[Mapping[str, Any]] = list(response.get("Messages", ()))
        if receipt.hand_over(messages):
            return messages
        for message in messages:
            self._report_return(self._return_sync(queue_url, message), "abandoned")
        return []

    async def _return_now(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        """받은 메시지를 곧바로 다시 보이게 합니다. 꺼지는 중에도 취소되지 않고, `RETURN_TIMEOUT_SECONDS` 안에 끝나지 않으면 기다리지 않습니다."""
        returned = False
        with anyio.CancelScope(shield=True), anyio.move_on_after(RETURN_TIMEOUT_SECONDS) as scope:
            returned = await _in_daemon_thread(partial(self._return_sync, queue_url, message))
        if scope.cancelled_caught:
            logger.warning(
                "큐 메시지를 되돌리다 시간을 넘겨 가시성 만료를 기다립니다: message_id=%s",
                message.get("MessageId"),
            )
        self._report_return(returned, reason)

    def _report_return(self, returned: bool, reason: str) -> None:
        self._report_message("returned" if returned else "return_failed", reason)

    def _return_sync(self, queue_url: str, message: Mapping[str, Any]) -> bool:
        try:
            self._client.change_message_visibility(
                QueueUrl=queue_url,
                ReceiptHandle=message["ReceiptHandle"],
                VisibilityTimeout=0,
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "큐 메시지를 곧바로 되돌리지 못했습니다: message_id=%s error_type=%s %s",
                message.get("MessageId"),
                type(error).__name__,
                failure_where(error),
            )
            return False
        return True

    async def _queue_url(self) -> str:
        response = await asyncio.to_thread(self._client.get_queue_url, QueueName=self._queue_name)
        return str(response["QueueUrl"])

    async def _handle(
        self, message: Mapping[str, Any], handlers: Mapping[str, Handler] | None = None
    ) -> Verdict:
        """메시지를 처리하고 어떻게 끝냈는지 돌려줍니다.

        Returns:
            지워도 되는 결과는 `_DELETABLE` 에 있습니다.
        """
        message_id = message.get("MessageId")
        try:
            envelope = json.loads(message["Body"])
            event_type = envelope["eventType"]
            payload = envelope["payload"]
        except (ValueError, KeyError, TypeError) as error:
            logger.warning(
                "큐 메시지 봉투를 못 읽어 남깁니다: message_id=%s error_type=%s %s",
                message_id,
                type(error).__name__,
                failure_where(error),
            )
            return "unreadable"
        handler = (handlers or self._handlers).get(event_type)
        if handler is None:
            logger.warning(
                "처리기가 없는 eventType 이라 지웁니다: event_type=%s event_id=%s",
                event_type,
                envelope.get("eventId"),
            )
            return "unknown_event"
        try:
            done = await handler(payload)
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "큐 메시지 처리에 실패해 남깁니다: event_type=%s event_id=%s error_type=%s %s",
                event_type,
                envelope.get("eventId"),
                type(error).__name__,
                failure_where(error),
            )
            self._observer.report_handler_failure(self._queue_name, type(error).__name__)
            return "failed"
        if done is False:
            logger.info(
                "다른 쪽이 처리 중이라 남깁니다: event_type=%s event_id=%s",
                event_type,
                envelope.get("eventId"),
            )
            return "busy"
        return "handled"

    async def _delete(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        """메시지를 지웁니다. 못 지우면 다시 받을 뿐입니다."""
        try:
            await _in_daemon_thread(
                partial(
                    self._client.delete_message,
                    QueueUrl=queue_url,
                    ReceiptHandle=message["ReceiptHandle"],
                )
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "처리한 큐 메시지를 못 지웠습니다: message_id=%s error_type=%s %s",
                message.get("MessageId"),
                type(error).__name__,
                failure_where(error),
            )
            self._report_message("delete_failed", reason)
            return
        self._report_message("deleted", reason)

    def _report_message(self, outcome: str, reason: str) -> None:
        self._observer.report_message(self._queue_name, outcome, reason)

    def _report_duration(self, started: float) -> None:
        self._observer.report_duration(self._queue_name, self._monotonic() - started)

    def _report_failure(self, error: Exception) -> None:
        """같은 실패는 처음 한 번만 올리고, 5분을 넘기면 ERROR 를 한 번 냅니다."""
        error_type = type(error).__name__
        self._observer.report_receive_failure(self._queue_name, error_type)
        now = self._monotonic()
        if self._failing_since is None:
            self._failing_since = now
        level = logging.DEBUG if self._failing == error_type else logging.WARNING
        self._failing = error_type
        logger.log(
            level,
            "큐 수신에 실패했습니다: queue=%s error_type=%s %s",
            self._queue_name,
            error_type,
            failure_where(error),
        )
        failing = now - self._failing_since
        if failing >= ALERT_AFTER_SECONDS and not self._alerted:
            self._alerted = True
            logger.error(
                "큐 수신이 5분 넘게 이어서 실패합니다: queue=%s error_type=%s failing_seconds=%d",
                self._queue_name,
                error_type,
                failing,
            )

    def _report_recovery(self) -> None:
        if self._failing_since is None:
            return
        logger.info(
            "큐 수신이 회복했습니다: queue=%s error_type=%s failing_seconds=%d",
            self._queue_name,
            self._failing,
            self._monotonic() - self._failing_since,
        )
        self._failing = None
        self._failing_since = None
        self._alerted = False


class _Receipt:
    """버린 long poll 에 늦게 온 메시지를 누가 되돌릴지 한 번만 정합니다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._abandoned = False
        self._handed: list[Mapping[str, Any]] = []

    def hand_over(self, messages: list[Mapping[str, Any]]) -> bool:
        with self._lock:
            if self._abandoned:
                return False
            self._handed = messages
            return True

    def abandon(self) -> list[Mapping[str, Any]]:
        with self._lock:
            self._abandoned = True
            return self._handed


async def _in_daemon_thread[T](call: Callable[[], T]) -> T:
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()

    def settle(outcome: Callable[[], None]) -> None:
        def apply() -> None:
            if not future.done():
                outcome()

        try:
            loop.call_soon_threadsafe(apply)
        except RuntimeError:
            pass

    def run() -> None:
        try:
            result = call()
        except BaseException as error:  # noqa: BLE001
            settle(partial(future.set_exception, error))
        else:
            settle(partial(future.set_result, result))

    threading.Thread(target=run, name="sqs-receive", daemon=True).start()
    return await future


DRAIN_SECONDS = 90
"""멈춘 뒤 도는 분석을 기다리는 상한입니다. 턴 드레인과 같은 때 시작해 ECS stopTimeout(120초) 안에서
취소·되돌림(각 3초)까지 끝납니다."""
REDELIVERY_ALERT_COUNT = 10
"""maxReceiveCount 20 의 절반입니다. 여기부터는 곧 DLQ 로 갈 수 있어 ERROR 로 알립니다."""


class IntakeGate(Protocol):
    def has_room(self) -> bool:
        """지금 새 메시지를 받아도 되는지 돌려줍니다."""
        ...


class AnalysisQueueConsumer(SqsConsumer):
    """분석 요청 큐 하나를 고정 일꾼 `workers` 개로 소비합니다.

    `stop_intake()` 뒤에 받은 메시지는 처리하지 않고 곧바로 되돌립니다.

    Args:
        event_type: 처리할 분석 요청 사건입니다. `additional_handlers` 에 등록한 사건도 처리합니다.
        label: 로그에 쓰는 이름입니다.
        queue_policy: 가시성 · 연장 주기 · 호출 시한을 정합니다.
    """

    def __init__(
        self,
        client_factory: Callable[[], AbstractAsyncContextManager[Any]],
        queue_name: str,
        handler: AnalysisHandler,
        *,
        workers: int,
        event_type: str,
        additional_handlers: Mapping[str, Handler] | None = None,
        label: str,
        observer: QueueConsumerObserver,
        queue_policy: AnalysisQueuePolicy,
        retry_seconds: float = 5.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        drain_seconds: float = DRAIN_SECONDS,
        intake: IntakeGate | None = None,
    ) -> None:
        if workers < 1:
            raise ValueError("분석 큐 일꾼은 하나 이상이어야 합니다")
        if queue_policy.read_timeout_seconds <= WAIT_SECONDS:
            raise ValueError(
                "SQS 읽기 시한이 수신 long poll 보다 길어야 정상 수신이 잘리지 않습니다"
            )
        super().__init__(
            None,
            queue_name,
            {},
            retry_seconds=retry_seconds,
            sleep=sleep,
            monotonic=monotonic,
            observer=observer,
        )
        self._open_client = client_factory
        self._analysis = handler
        self._additional_handlers = dict(additional_handlers or {})
        if event_type in self._additional_handlers:
            raise ValueError("기본 분석 이벤트 처리기를 덮어쓸 수 없습니다")
        self._workers = workers
        self._event_type = event_type
        self._label = label
        self._drain_seconds = drain_seconds
        self._intake = intake
        self._queue_policy = queue_policy
        self._group: TaskGroup | None = None
        self._deadline: TaskGroup | None = None
        self._queue_url_cache: str | None = None
        self._failing_workers: set[int] = set()
        self._redelivery_alerted: set[str] = set()
        observer.register_queue(queue_name)

    async def run(self) -> None:
        """일꾼들을 돌립니다. `stop_intake()` 뒤에는 도는 분석이 끝나야 돌아오고, 상한을 넘기면 취소해 곧바로 되돌립니다."""
        async with anyio.create_task_group() as deadline:
            self._deadline = deadline
            while not self._stopped:
                try:
                    await self._serve()
                except Exception as error:  # noqa: BLE001
                    self._report_failure(error)
                    await self._sleep(self._retry_seconds)
            deadline.cancel_scope.cancel()
        self._deadline = None

    async def _serve(self) -> None:
        async with self._open_client() as client:
            self._client = client
            self._queue_url_cache = None
            async with anyio.create_task_group() as group:
                self._group = group
                for worker in range(self._workers):
                    group.start_soon(self._work, worker)

    def stop_intake(self) -> None:
        """새 메시지를 더 받지 않습니다. 여러 번 불러도 됩니다."""
        if self._stopped:
            return
        self._stopped = True
        if self._deadline is not None:
            self._deadline.start_soon(self._cancel_after_drain)

    async def _cancel_after_drain(self) -> None:
        await self._sleep(self._drain_seconds)
        if self._group is not None:
            logger.warning("종료 상한 안에 못 끝낸 %s을 취소하고 되돌립니다", self._label)
            self._group.cancel_scope.cancel()

    async def _work(self, worker: int) -> None:
        """일꾼 하나를 돌립니다. 실패는 일꾼마다 따로 셉니다."""
        while not self._stopped:
            if self._intake is not None and not self._intake.has_room():
                await self._sleep(PROBE_SECONDS)
                continue
            try:
                await self._take_one(await self._queue_url())
            except Exception as error:  # noqa: BLE001
                self._failing_workers.add(worker)
                self._report_failure(error)
                await self._sleep(self._retry_seconds)
            else:
                self._failing_workers.discard(worker)
                if not self._failing_workers:
                    self._report_recovery()

    async def _queue_url(self) -> str:
        if self._queue_url_cache is None:
            response = await self._client.get_queue_url(QueueName=self._queue_name)
            self._queue_url_cache = str(response["QueueUrl"])
        return self._queue_url_cache

    async def _take_one(self, queue_url: str) -> None:
        """메시지 하나를 받아 처리합니다. 받기 실패는 그대로 올리고, 받은 뒤의 실패는 여기서 끝냅니다."""
        response = await self._client.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=WAIT_SECONDS,
            AttributeNames=["ApproximateReceiveCount"],
        )
        for message in response.get("Messages", ()):
            if self._stopped:
                await self._return_now(queue_url, message, "shutdown")
                continue
            self._alert_redelivered(message)
            await self._process(queue_url, message)

    async def _return_now(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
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
                logger.warning(
                    "큐 메시지를 곧바로 되돌리지 못했습니다: message_id=%s error_type=%s %s",
                    message.get("MessageId"),
                    type(error).__name__,
                    failure_where(error),
                )
        if scope.cancelled_caught:
            logger.warning(
                "큐 메시지를 되돌리다 시간을 넘겨 가시성 만료를 기다립니다: message_id=%s",
                message.get("MessageId"),
            )
        self._report_return(returned, reason)

    async def _delete(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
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
            self._report_message("delete_failed", reason)
            return
        self._report_message("deleted", reason)

    async def _process(self, queue_url: str, message: Mapping[str, Any]) -> None:
        handlers: dict[str, Handler] = {
            **self._additional_handlers,
            self._event_type: self._analysis,
        }
        verdict: Verdict | None = None
        started = self._monotonic()
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(self._keep_invisible, queue_url, message)
                verdict = await self._handle(message, handlers)
                group.cancel_scope.cancel()
        except asyncio.CancelledError:
            if verdict in _DELETABLE:
                await self._delete_now(queue_url, message, verdict)
            else:
                await self._return_now(queue_url, message, "shutdown")
            raise
        finally:
            self._report_duration(started)
        if verdict in _DELETABLE:
            await self._delete_now(queue_url, message, verdict)
        elif verdict is not None:
            self._report_message("kept", verdict)

    async def _delete_now(self, queue_url: str, message: Mapping[str, Any], reason: str) -> None:
        with anyio.CancelScope(shield=True), anyio.move_on_after(RETURN_TIMEOUT_SECONDS) as scope:
            await self._delete(queue_url, message, reason)
        if scope.cancelled_caught:
            logger.warning(
                "처리한 큐 메시지를 지우다 시간을 넘겨 한 번 더 받을 수 있습니다: message_id=%s",
                message.get("MessageId"),
            )
            self._report_message("delete_failed", reason)
        self._redelivery_alerted.discard(str(message.get("MessageId")))

    def _alert_redelivered(self, message: Mapping[str, Any]) -> None:
        """받기 횟수가 문턱을 넘은 메시지를 한 번 알립니다."""
        count = int(message.get("Attributes", {}).get("ApproximateReceiveCount", 0))
        message_id = str(message.get("MessageId"))
        if count < REDELIVERY_ALERT_COUNT or message_id in self._redelivery_alerted:
            return
        self._redelivery_alerted.add(message_id)
        logger.error(
            "%s 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=%s receive_count=%d",
            self._label,
            _request_id(message),
            count,
        )

    async def _keep_invisible(self, queue_url: str, message: Mapping[str, Any]) -> None:
        """도는 동안 메시지의 가시성 기한을 주기마다 늘립니다.

        연속 실패가 `extend_failures_before_alert` 에 이르면 ERROR 를 한 번 내고 계속 돕니다.
        """
        policy = self._queue_policy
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
                        _request_id(message),
                    )
            else:
                failures = 0
            wait = max(0.0, policy.extend_every_seconds - (self._monotonic() - started))


def _request_id(message: Mapping[str, Any]) -> str | None:
    """메시지 본문에서 요청 ID 만 꺼냅니다."""
    try:
        return str(json.loads(message["Body"])["payload"]["requestId"])
    except (ValueError, KeyError, TypeError):
        return None

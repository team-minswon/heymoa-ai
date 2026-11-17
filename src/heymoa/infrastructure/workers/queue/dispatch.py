"""큐 메시지 봉투를 읽어 `eventType` 별 처리기에 넘깁니다."""

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Literal

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver

__all__ = ["DELETABLE", "Handler", "MessageDispatcher", "Verdict"]

logger = logging.getLogger(__name__)

type Handler = Callable[[Mapping[str, Any]], Awaitable[bool | None]]
"""`False` 를 돌려주면 실패로 세지 않고 남깁니다 — 같은 일을 다른 쪽이 쥐고 있을 때입니다."""

type Verdict = Literal["handled", "unknown_event", "unreadable", "failed", "busy"]
"""처리기가 메시지를 어떻게 끝냈나입니다. 앞의 둘만 지웁니다."""
DELETABLE: frozenset[Verdict] = frozenset({"handled", "unknown_event"})


class MessageDispatcher:
    """메시지를 `eventType` 에 맞는 처리기로 처리합니다."""

    def __init__(
        self,
        handlers: Mapping[str, Handler],
        *,
        queue_name: str,
        observer: QueueConsumerObserver,
    ) -> None:
        self._handlers = handlers
        self._queue_name = queue_name
        self._observer = observer

    async def handle(self, message: Mapping[str, Any]) -> Verdict:
        """메시지를 처리하고 어떻게 끝냈는지 돌려줍니다.

        Returns:
            지워도 되는 결과는 `DELETABLE` 에 있습니다.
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
        handler = self._handlers.get(event_type)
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

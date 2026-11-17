"""동기 boto3 SQS 클라이언트를 이벤트 루프를 막지 않고 부릅니다."""

import asyncio
import threading
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

__all__ = ["Receipt", "ThreadedSqsClient", "in_daemon_thread"]


class ThreadedSqsClient:
    """`QueueMessages` 가 쓰는 SQS 호출을 동기 클라이언트로 대신합니다."""

    def __init__(self, client: Any) -> None:
        """동기 클라이언트를 감쌉니다.

        Args:
            client: 동기 boto3 SQS 클라이언트입니다.
        """
        self._client = client

    async def get_queue_url(self, **kwargs: Any) -> Any:
        return await asyncio.to_thread(self._client.get_queue_url, **kwargs)

    async def change_message_visibility(self, **kwargs: Any) -> Any:
        return await in_daemon_thread(partial(self._client.change_message_visibility, **kwargs))

    async def delete_message(self, **kwargs: Any) -> Any:
        return await in_daemon_thread(partial(self._client.delete_message, **kwargs))


class Receipt:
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


async def in_daemon_thread[T](call: Callable[[], T]) -> T:
    """`call` 을 데몬 스레드에서 돌리고 결과를 기다립니다. 꺼질 때 스레드를 기다리지 않습니다."""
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

"""백그라운드 작업이 끝난 순간을 한 줄로 남깁니다. 종료 때까지 기다리지 않고 죽은 그때 드러냅니다."""

import asyncio
import logging
from collections.abc import Callable

from heymoa.application.services.failure_sites import failure_where

__all__ = ["report_task_exit"]

logger = logging.getLogger(__name__)


def report_task_exit(
    task: "asyncio.Task[object]", *, stop_requested: Callable[[], bool] = lambda: False
) -> None:
    """`add_done_callback` 에 겁니다. 돌아야 할 루프가 돌아오면 그것도 이상입니다.

    `stop_requested` 가 참이면 멈추라고 해서 돌아온 것이라 안내 한 줄입니다.
    """
    name = task.get_name()
    if task.cancelled():
        logger.info("백그라운드 작업이 멈췄습니다: task=%s", name)
        return
    error = task.exception()
    if error is None and stop_requested():
        logger.info("백그라운드 작업이 멈추라는 요청대로 끝났습니다: task=%s", name)
        return
    if error is None:
        logger.warning("백그라운드 작업이 스스로 끝났습니다: task=%s", name)
        return
    logger.error(
        "백그라운드 작업이 죽었습니다: task=%s error_type=%s %s",
        name,
        type(error).__name__,
        failure_where(error),
    )

"""task group 이 묶어 올린 예외를 부르는 쪽이 원래 모양으로 보게 되돌립니다."""

import asyncio

from heymoa.application.services.task_groups import unwrap_error


def test_묶인_예외가_하나면_그_예외를_그대로_돌려줍니다() -> None:
    cancelled = asyncio.CancelledError()
    assert unwrap_error(BaseExceptionGroup("작업 묶음", [cancelled])) is cancelled


def test_묶인_예외가_여럿이면_하나를_골라_버리지_않고_묶음째_돌려줍니다() -> None:
    grouped = BaseExceptionGroup("작업 묶음", [asyncio.CancelledError(), KeyboardInterrupt()])
    assert unwrap_error(grouped) is grouped

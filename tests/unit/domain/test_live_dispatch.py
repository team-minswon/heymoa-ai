"""시도를 다시 드는 규칙입니다. 저장소와 대역이 같은 함수를 부릅니다."""

import pytest

from heymoa.domain.value_objects.live_dispatch import (
    is_closing_delivery,
    is_exhausted,
    next_watermark,
    reprocess_delay_seconds,
)


@pytest.mark.parametrize(("delivery", "expected"), [(1, False), (2, False), (3, True), (4, True)])
def test_배달_상한은_그_횟수에_닿을_때_소진입니다(delivery: int, expected: bool) -> None:
    assert is_exhausted(delivery, 3) is expected


@pytest.mark.parametrize(
    ("delivery", "expected"),
    [(1, 30.0), (2, 60.0), (3, 120.0), (7, 1800.0), (20, 1800.0), (1025, 1800.0), (10**6, 1800.0)],
)
def test_다시_들기까지의_대기는_회차마다_두_배이고_상한에서_멈춥니다(
    delivery: int, expected: float
) -> None:
    assert reprocess_delay_seconds(delivery, 30.0, 1800.0) == expected


def test_watermark는_뒤로는_그대로이고_종료_경계를_넘지_않습니다() -> None:
    """뒤의 구간은 대기 칸에서 다시 든 것이라 워터마크가 그대로입니다."""
    assert next_watermark(2, 5, 4) == 4
    assert next_watermark(3, None, 2) == 3
    with pytest.raises(ValueError):
        next_watermark(0, 3, 4)


def test_처리된_구간에_든_줄만_덮였다고_봅니다() -> None:
    from heymoa.domain.value_objects.live_dispatch import is_covered

    assert [is_covered(s, ((1, 3), (6, 6))) for s in range(1, 8)] == [
        True,
        True,
        True,
        False,
        False,
        True,
        False,
    ]


@pytest.mark.parametrize(("count", "phase"), [(1, "first"), (3, "retry"), (4, "reprocess")])
def test_배달_단계는_상한을_넘으면_재처리입니다(count: int, phase: str) -> None:
    from heymoa.domain.value_objects.live_dispatch import delivery_phase

    assert delivery_phase(count, 3).value == phase


def test_닫는_선의_배달에서_닫습니다() -> None:
    assert is_closing_delivery(5, 5) is True


def test_닫는_선_앞의_배달은_닫지_않습니다() -> None:
    assert is_closing_delivery(4, 5) is False

"""바깥 HTTP 상태의 거절 판정입니다."""

import pytest

from heymoa.infrastructure.failures import is_rejection


@pytest.mark.parametrize(
    ("status", "rejected"), [(400, True), (404, True), (408, False), (429, False), (500, False)]
)
def test_408_429_와_5xx_는_다시_해_볼_만합니다(status: int, rejected: bool) -> None:
    assert is_rejection(status) is rejected

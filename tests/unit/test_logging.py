"""로그 설정이 실제로 먹는가."""

import logging
from collections.abc import Iterator

import pytest

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import LOG_FORMAT, create_app


@pytest.fixture(autouse=True)
def restore_root_level() -> Iterator[None]:
    """루트 로거는 전역입니다. 여기서 바꾼 채로 두면 뒤에 도는 테스트가 흔들립니다."""
    before = logging.getLogger().level
    yield
    logging.getLogger().setLevel(before)


def test_설정한_레벨이_루트_로거에_먹는다() -> None:
    create_app(Settings(log_level="WARNING"))

    assert logging.getLogger().level == logging.WARNING


def test_기본은_INFO다() -> None:
    create_app(Settings())

    assert logging.getLogger().level == logging.INFO


def test_포맷에_시각과_로거_이름이_들어간다() -> None:
    """어느 모듈이 언제 찍었는지 없으면 로그를 추적할 수 없습니다."""
    assert "%(asctime)s" in LOG_FORMAT
    assert "%(name)s" in LOG_FORMAT
    assert "%(levelname)" in LOG_FORMAT

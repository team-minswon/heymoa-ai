"""로그 설정이 실제로 먹는가."""

import logging
from collections.abc import Iterator

import pytest
from pydantic import ValidationError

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
    record = logging.LogRecord(
        name="heymoa_ai.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="분석을 마쳤습니다",
        args=(),
        exc_info=None,
    )

    formatted = logging.Formatter(LOG_FORMAT).format(record)

    assert "heymoa_ai.test" in formatted
    assert "분석을 마쳤습니다" in formatted
    assert "INFO" in formatted


@pytest.mark.parametrize("given", ["debug", " Debug ", "DEBUG"])
def test_레벨은_소문자로_줘도_받는다(given: str) -> None:
    """환경변수를 소문자로 쓰는 관행이 흔합니다. 그대로 넘기면 기동에서 터집니다."""
    create_app(Settings(log_level=given))

    assert logging.getLogger().level == logging.DEBUG


def test_레벨이_아닌_값은_기동을_막는다() -> None:
    """오타를 조용히 무시하면 로그가 안 나오는 이유를 못 찾습니다."""
    with pytest.raises(ValidationError):
        Settings(log_level="verbose")

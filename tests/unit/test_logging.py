"""로그 설정이 실제로 먹는가."""

import logging
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from pydantic import ValidationError

from heymoa_ai.platform.bootstrap.app import create_app
from heymoa_ai.platform.config.settings import ObservabilitySettings, Settings
from heymoa_ai.platform.observability.logging import (
    LOG_FORMAT,
    UVICORN_LOGGERS,
    _OtelIdsFilter,
)


@pytest.fixture(autouse=True)
def restore_root_level() -> Iterator[None]:
    """루트 로거는 전역입니다. 여기서 바꾼 채로 두면 뒤에 도는 테스트가 흔들립니다."""
    root = logging.getLogger()
    before_level = root.level
    before_handlers = list(root.handlers)
    yield
    root.setLevel(before_level)
    # 파일 핸들러를 붙이는 테스트가 있어서 핸들러도 되돌립니다. 안 그러면 뒤에 도는
    # 테스트가 tmp_path에 계속 씁니다.
    for handler in list(root.handlers):
        if handler not in before_handlers:
            handler.close()
            root.removeHandler(handler)


def test_설정한_레벨이_루트_로거에_먹는다() -> None:
    create_app(Settings(observability=ObservabilitySettings(log_level="WARNING")))

    assert logging.getLogger().level == logging.WARNING


def test_기본은_INFO다() -> None:
    create_app(Settings())

    assert logging.getLogger().level == logging.INFO


def _record() -> logging.LogRecord:
    return logging.LogRecord(
        name="heymoa_ai.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="분석을 마쳤습니다",
        args=(),
        exc_info=None,
    )


def test_포맷에_시각과_로거_이름이_들어간다() -> None:
    """어느 모듈이 언제 찍었는지 없으면 로그를 추적할 수 없습니다."""
    record = _record()
    _OtelIdsFilter().filter(record)

    formatted = logging.Formatter(LOG_FORMAT).format(record)

    assert "heymoa_ai.test" in formatted
    assert "분석을 마쳤습니다" in formatted
    assert "INFO" in formatted


def test_계측이_없어도_로그가_깨지지_않는다() -> None:
    """`LoggingInstrumentor`는 `opentelemetry-instrument`로 띄웠을 때만 붙습니다.

    로컬 `uvicorn`과 pytest에는 없어서 `otelTraceID`가 레코드에 안 생깁니다. 필터가
    메우지 않으면 포맷이 그 속성을 참조하다 **줄마다 터집니다.**
    """
    record = _record()
    assert not hasattr(record, "otelTraceID")

    _OtelIdsFilter().filter(record)

    assert logging.Formatter(LOG_FORMAT).format(record).count("-") >= 2


def test_계측이_있으면_trace_id가_그대로_찍힌다() -> None:
    """필터가 이미 있는 값을 덮으면 상관이 끊깁니다."""
    record = _record()
    record.otelTraceID = "e11ba74967f1fe32932c476c6598db84"
    record.otelSpanID = "e61e0b2fa8907d80"

    _OtelIdsFilter().filter(record)

    assert "e11ba74967f1fe32932c476c6598db84" in logging.Formatter(LOG_FORMAT).format(record)


def test_log_dir을_주면_파일에도_쓴다(tmp_path: Path) -> None:
    """운영에서 이 파일이 유일한 포렌식 사본입니다. 안 생기면 유실 시 볼 것이 없습니다."""
    create_app(Settings(observability=ObservabilitySettings(log_dir=str(tmp_path / "logs"))))

    logging.getLogger("heymoa_ai.test").info("분석을 마쳤습니다")

    written = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "분석을 마쳤습니다" in written


def test_log_dir이_없으면_파일_핸들러를_안_붙인다() -> None:
    """기본값이 파일 쓰기이면 로컬·CI가 `/var/log` 권한으로 죽습니다."""
    create_app(Settings())

    handlers = logging.getLogger().handlers
    assert not any(isinstance(handler, RotatingFileHandler) for handler in handlers)


@pytest.mark.parametrize("name", UVICORN_LOGGERS)
def test_uvicorn_로그도_파일에_남는다(name: str, tmp_path: Path) -> None:
    """uvicorn은 `propagate=False`에 자기 핸들러를 씁니다.

    그대로 두면 **기동 오류와 접근 로그가 파일에도 OTLP에도 안 남고** Docker json-file에만
    남는데, 그건 배포가 컨테이너를 교체하면 사라집니다. 앱이 왜 못 떴는지가 배포와 함께
    없어지는 셈입니다.
    """
    uvicorn_logger = logging.getLogger(name)
    uvicorn_logger.addHandler(logging.NullHandler())
    uvicorn_logger.propagate = False

    create_app(Settings(observability=ObservabilitySettings(log_dir=str(tmp_path / "logs"))))
    uvicorn_logger.warning("기동에 실패했습니다")

    written = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "기동에 실패했습니다" in written
    assert not uvicorn_logger.handlers, "자기 핸들러가 남으면 같은 줄이 두 번 찍힙니다"


@pytest.mark.parametrize("given", ["debug", " Debug ", "DEBUG"])
def test_레벨은_소문자로_줘도_받는다(given: str) -> None:
    """환경변수를 소문자로 쓰는 관행이 흔합니다. 그대로 넘기면 기동에서 터집니다."""
    create_app(Settings(observability=ObservabilitySettings(log_level=given)))

    assert logging.getLogger().level == logging.DEBUG


def test_레벨이_아닌_값은_기동을_막는다() -> None:
    """오타를 조용히 무시하면 로그가 안 나오는 이유를 못 찾습니다."""
    with pytest.raises(ValidationError):
        Settings(observability=ObservabilitySettings(log_level="verbose"))

"""로그 설정이 실제로 먹는가.

레벨 문자열을 받아들이는 규칙은 `config/settings.py`가 갖고 그쪽에서 봅니다.
여기서 보는 것은 그 값이 루트 로거와 파일에 닿는가입니다.
"""

import logging
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from heymoa.infrastructure.observability.logging import (
    LOG_FORMAT,
    UVICORN_LOGGERS,
    _OtelIdsFilter,
    configure,
)

LOGGER_NAME = "heymoa.test"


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


def _record() -> logging.LogRecord:
    return logging.LogRecord(
        name=LOGGER_NAME,
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="분석을 마쳤습니다",
        args=(),
        exc_info=None,
    )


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
    configure("INFO", str(tmp_path / "logs"))

    logging.getLogger(LOGGER_NAME).info("분석을 마쳤습니다")

    assert "분석을 마쳤습니다" in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


def test_log_dir이_없으면_파일_핸들러를_안_붙인다() -> None:
    """기본값이 파일 쓰기이면 로컬·CI가 `/var/log` 권한으로 죽습니다."""
    configure("INFO")

    assert not any(isinstance(h, RotatingFileHandler) for h in logging.getLogger().handlers)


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

    configure("INFO", str(tmp_path / "logs"))
    uvicorn_logger.warning("기동에 실패했습니다")

    assert "기동에 실패했습니다" in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", UVICORN_LOGGERS)
def test_uvicorn의_자기_핸들러를_떼어낸다(name: str) -> None:
    """남겨두면 같은 줄이 두 번 찍힙니다."""
    uvicorn_logger = logging.getLogger(name)
    uvicorn_logger.addHandler(logging.NullHandler())

    configure("INFO")

    assert not uvicorn_logger.handlers


def test_파일이_무한히_자라지_않는다(tmp_path: Path) -> None:
    """**디스크를 지키는 유일한 장치입니다.** EC2 사용률을 볼 수단이 없습니다."""
    configure("INFO", str(tmp_path / "logs"))

    files = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)]

    assert files[0].maxBytes > 0 and files[0].backupCount > 0


def test_헬스체크_접근_로그는_안_남긴다(tmp_path: Path) -> None:
    """성공할 때만 남고 실패는 다른 데서 알리는 로그입니다.

    ECS 컨테이너 헬스체크가 30초마다 자기를 부르는데, 성공하면 `200 OK` 한 줄이 말해 주는
    것이 없고 실패하면 ECS 가 태스크를 교체해 **그것이 서비스 이벤트에 남습니다.**
    실측에서 ai 로그의 27%(75줄 중 20줄)였습니다.
    """
    configure("INFO", str(tmp_path / "logs"))
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "127.0.0.1:56092", "GET", "/health", "1.1", 200
    )

    assert "/health" not in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


def test_실제_요청_접근_로그는_그대로_남긴다(tmp_path: Path) -> None:
    """접근 로그 자체를 끄는 것이 아닙니다."""
    configure("INFO", str(tmp_path / "logs"))
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "10.30.1.5:4321",
        "POST",
        "/internal/v1/project-analyses",
        "1.1",
        202,
    )

    written = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "/internal/v1/project-analyses" in written


def test_비슷한_경로는_안_거른다(tmp_path: Path) -> None:
    """앞뒤 공백으로 경로 칸을 그대로 집습니다 — `/healthz` 는 다른 경로입니다."""
    configure("INFO", str(tmp_path / "logs"))
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "10.30.1.5:4321", "GET", "/healthz", "1.1", 200
    )

    assert "/healthz" in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


def test_설정한_레벨이_루트_로거에_먹는다() -> None:
    configure("WARNING")

    assert logging.getLogger().level == logging.WARNING


def _httpx_line(status: int, reason: str) -> None:
    logging.getLogger("httpx").info(
        'HTTP Request: %s %s "%s %d %s"',
        "GET",
        "http://heymoa-server:8080/internal/v1/notes/transcript-cursors",
        "HTTP/1.1",
        status,
        reason,
    )


def test_httpx_정상_응답_줄은_안_남긴다(tmp_path: Path) -> None:
    """실시간 discovery 가 매초 부르는 200 줄이 ai 로그의 95% 였습니다."""
    configure("INFO", str(tmp_path / "logs"))
    _httpx_line(200, "OK")

    assert "HTTP Request" not in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


@pytest.mark.parametrize(("status", "reason"), [(404, "Not Found"), (503, "Service Unavailable")])
def test_httpx_실패_응답_줄은_남긴다(status: int, reason: str, tmp_path: Path) -> None:
    configure("INFO", str(tmp_path / "logs"))
    _httpx_line(status, reason)

    assert f"{status} {reason}" in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")


def test_httpx_경고는_상태와_무관하게_남긴다(tmp_path: Path) -> None:
    configure("INFO", str(tmp_path / "logs"))
    configure("INFO", str(tmp_path / "logs"))
    logging.getLogger("httpx").warning("연결이 불안정합니다")

    assert "연결이 불안정합니다" in (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")

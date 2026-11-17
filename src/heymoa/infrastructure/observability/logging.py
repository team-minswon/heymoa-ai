"""로그 형식과 파일 출력을 설정합니다."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

__all__ = ["LOG_FORMAT", "QUIET_ACCESS_PATHS", "configure"]

LOG_FORMAT = "%(asctime)s [%(otelTraceID)s,%(otelSpanID)s] %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 로그 형식입니다."""

MAX_BYTES = 50 * 1024 * 1024
BACKUP_COUNT = 20
"""회전 로그 파일을 남길 개수입니다."""


class _OtelIdsFilter(logging.Filter):
    """`otelTraceID`·`otelSpanID` 가 없는 레코드를 `-` 로 메웁니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "otelTraceID"):
            record.otelTraceID = "-"
            record.otelSpanID = "-"
        return True


UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
"""자기 핸들러를 붙이고 전파를 끄는 uvicorn 로거 이름입니다."""

QUIET_ACCESS_PATHS = (" /health ",)
"""접근 로그에서 뺄 경로입니다. 앞뒤 공백으로 경로 칸 전체를 맞춥니다."""


class _QuietAccessFilter(logging.Filter):
    """헬스체크 접근 로그를 버립니다. `uvicorn.access` 에만 붙습니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(path in message for path in QUIET_ACCESS_PATHS)


class _QuietHttpxOkFilter(logging.Filter):
    """httpx 가 요청마다 남기는 2xx 응답 INFO 줄을 버립니다. `httpx` 로거에만 붙습니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 4 or not isinstance(args[3], int):
            return True
        return not (record.levelno == logging.INFO and 200 <= args[3] < 300)


def _route_uvicorn_to_root() -> None:
    """uvicorn 로거의 자기 핸들러를 떼고 루트로 전파합니다."""
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        logger.propagate = True
    logging.getLogger("uvicorn.access").addFilter(_QuietAccessFilter())


def _quiet_httpx_ok() -> None:
    """`httpx` 로거에 2xx 필터를 한 번만 붙입니다."""
    logger = logging.getLogger("httpx")
    if not any(isinstance(f, _QuietHttpxOkFilter) for f in logger.filters):
        logger.addFilter(_QuietHttpxOkFilter())


def configure(level: str, log_dir: str | None = None) -> None:
    """루트 로거에 형식·레벨·필터를 겁니다.

    Args:
        level: 로그 레벨 이름입니다.
        log_dir: 회전 파일 핸들러를 둘 폴더입니다. None 이면 파일에 쓰지 않습니다.
    """
    logging.basicConfig(format=LOG_FORMAT)

    root = logging.getLogger()
    root.setLevel(level)
    _route_uvicorn_to_root()
    _quiet_httpx_ok()

    otel_ids = _OtelIdsFilter()
    for handler in root.handlers:
        handler.addFilter(otel_ids)

    if log_dir is None:
        return

    directory = Path(log_dir)
    directory.mkdir(parents=True, exist_ok=True)

    file_handler = RotatingFileHandler(
        directory / "app.log",
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    file_handler.addFilter(otel_ids)
    root.addHandler(file_handler)

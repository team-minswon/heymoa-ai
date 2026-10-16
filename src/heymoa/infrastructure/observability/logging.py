"""로그 형식과 파일 출력.

**파일은 포렌식 사본이지 Grafana로 백필되는 경로가 아닙니다.** OTLP가 유실된 구간은
Loki 검색·대시보드·알럿에서 영영 비어 있고, ssh로 이 파일을 읽는 것이 유일한 복구
수단입니다.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

__all__ = ["LOG_FORMAT", "QUIET_ACCESS_PATHS", "configure"]

LOG_FORMAT = "%(asctime)s [%(otelTraceID)s,%(otelSpanID)s] %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. 구조화된 사본은 OTLP가 따로 보내서 JSON으로 안 갑니다.

`otelTraceID`·`otelSpanID`는 `opentelemetry-instrument`로 띄웠을 때 계측이 심고,
없을 때는 아래 필터가 메웁니다.
"""

MAX_BYTES = 50 * 1024 * 1024
BACKUP_COUNT = 20
"""50MB × 20 ≈ 1GB입니다. heymoa-server의 logback과 같은 수준으로 맞춥니다.

**디스크를 지키는 유일한 장치입니다** — EC2 사용률을 볼 수단이 없습니다.
"""


class _OtelIdsFilter(logging.Filter):
    """`otelTraceID`·`otelSpanID`가 없는 레코드를 `-`로 메웁니다.

    **이게 없으면 계측 없는 환경(로컬·pytest)에서 모든 로그가 `--- Logging error ---`가
    됩니다.** 포맷을 환경별로 나누지 않는 이유는 그 순간 둘이 갈라지기 때문입니다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "otelTraceID"):
            record.otelTraceID = "-"
            record.otelSpanID = "-"
        return True


UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
"""uvicorn이 자기 핸들러를 붙이고 `propagate=False`로 잠가두는 로거들입니다."""

QUIET_ACCESS_PATHS = (" /health ",)
"""접근 로그에서 뺄 경로입니다. 앞뒤 공백은 uvicorn 형식(`"GET /health HTTP/1.1"`)의
경로 칸을 그대로 집어 `/healthz` 같은 다른 경로를 안 건드리게 합니다.

**성공할 때만 남고 실패는 다른 데서 알리는 로그입니다.** ECS 컨테이너 헬스체크가
30초마다 컨테이너 안에서 자기를 부르는데, 성공하면 `200 OK` 한 줄이 말해주는 것이 없고
실패하면 `retries` 를 넘겨 **ECS 가 태스크를 교체하고 그것이 서비스 이벤트에 남습니다.**
쓸모없을 때만 시끄럽습니다 — 실측에서 ai 로그의 **27%(75줄 중 20줄)** 였습니다.

접근 로그 자체는 끄지 않습니다. 실제 요청 로그는 쓸모가 있습니다."""


class _QuietAccessFilter(logging.Filter):
    """헬스체크 접근 로그를 버립니다. `uvicorn.access` 에만 붙습니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(path in message for path in QUIET_ACCESS_PATHS)


class _QuietHttpxOkFilter(logging.Filter):
    """httpx 가 요청마다 남기는 정상(2xx) 응답 INFO 줄을 버립니다. `httpx` 로거에만 붙습니다.

    성공은 지표와 trace 가 이미 말하고, 실패는 4xx/5xx 줄과 호출한 쪽의 예외 로그가 남습니다.
    실시간 discovery 가 매초 부르면 ai 로그의 95% 가 이 줄이었습니다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 4 or not isinstance(args[3], int):
            return True
        return not (record.levelno == logging.INFO and 200 <= args[3] < 300)


def _route_uvicorn_to_root() -> None:
    """uvicorn 로그를 루트로 흘려보냅니다.

    **이게 없으면 기동 오류와 접근 로그가 파일에도 OTLP에도 안 남습니다.** uvicorn은
    자기 핸들러로 stdout에만 쓰고 `propagate=False`라 루트를 거치지 않는데, 파일 핸들러와
    OTel 핸들러는 둘 다 루트에 붙습니다. 그러면 그 로그가 갈 곳은 Docker `json-file`뿐이고,
    그건 배포가 컨테이너를 교체하면 사라집니다 — **앱이 왜 못 떴는지가 배포와 함께
    없어집니다.**

    자기 핸들러를 떼고 전파를 켭니다. 남겨두면 같은 줄이 두 번 찍힙니다.
    """
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        logger.propagate = True
    # 로거에 걸어야 전파 전에 걸러집니다. 핸들러에 걸면 파일과 OTLP 에 각각 걸어야 합니다.
    logging.getLogger("uvicorn.access").addFilter(_QuietAccessFilter())


def _quiet_httpx_ok() -> None:
    """같은 필터가 두 번 붙지 않게 합니다. `configure` 는 테스트에서 여러 번 불립니다."""
    logger = logging.getLogger("httpx")
    if not any(isinstance(f, _QuietHttpxOkFilter) for f in logger.filters):
        logger.addFilter(_QuietHttpxOkFilter())


def configure(level: str, log_dir: str | None = None) -> None:
    """루트 로거에 형식·레벨·필터를 걸고, `log_dir`이 있으면 회전 파일 핸들러를 붙입니다.

    레벨을 따로 세우는 이유 — `basicConfig`는 루트에 핸들러가 이미 있으면 아무것도 하지
    않습니다. pytest가 핸들러를 붙여둔 상태에서도 레벨과 필터는 적용돼야 합니다.

    `log_dir`이 없으면 파일 핸들러를 만들지 않습니다. 로컬·테스트에서 `/var/log`에 쓰려다
    권한으로 죽는 것이 기본 동작이 되면 안 됩니다.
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

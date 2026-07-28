"""로그 형식과 파일 출력 (APP-255).

모듈 이름을 `logging`으로 두지 않은 이유 — 패키지 안에 그 이름이 있으면 읽는 사람이 표준
라이브러리와 헷갈립니다. 동작에는 문제가 없지만(파이썬 3의 절대 import) 여기서 아낄 이유가
없습니다.

**파일은 포렌식 사본이지 Grafana로 백필되는 경로가 아닙니다.** OTLP로 보내던 로그가
유실되면 이 파일을 ssh로 읽는 것이 유일한 복구 수단이고, 그 구간은 Loki 검색·대시보드·알럿에서
영영 비어 있습니다. 안전망의 범위를 이 선에서 이해하세요 (APP-248 항목 2).
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

__all__ = ["LOG_FORMAT", "configure"]

LOG_FORMAT = "%(asctime)s [%(otelTraceID)s,%(otelSpanID)s] %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. JSON으로 가지 않습니다 — 이 파일은 ssh로 읽는 용도이고 구조화된
사본은 OTLP가 따로 보냅니다. 둘은 독립이라 한쪽 형식이 다른 쪽을 제약하지 않습니다.

`otelTraceID`·`otelSpanID`는 OTel의 `LoggingInstrumentor`가 심습니다. 없을 때는 아래 필터가
메웁니다.
"""

MAX_BYTES = 50 * 1024 * 1024
BACKUP_COUNT = 20
"""50MB × 20 ≈ 1GB. heymoa-server의 logback `totalSizeCap`과 같은 수준으로 맞춥니다.

상한이 지금 디스크를 지키는 유일한 장치입니다 — EC2의 디스크 사용률을 볼 수단이 없습니다
(APP-248 항목 4).
"""


class _OtelIdsFilter(logging.Filter):
    """`otelTraceID`·`otelSpanID`가 없는 레코드를 `-`로 메웁니다.

    **이게 없으면 계측이 없는 환경에서 모든 로그가 깨집니다.** 두 속성을 심는
    `LoggingInstrumentor`는 `opentelemetry-instrument`로 띄웠을 때만 붙습니다. 로컬 개발과
    테스트는 그냥 `uvicorn`·`pytest`라 속성이 없고, 포맷이 그것을 참조하면 파이썬 logging이
    줄마다 `--- Logging error ---`를 냅니다.

    포맷을 환경별로 둘로 나누지 않는 이유는 그 순간 둘이 갈라지기 때문입니다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "otelTraceID"):
            record.otelTraceID = "-"
            record.otelSpanID = "-"
        return True


UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
"""uvicorn이 자기 핸들러를 붙이고 `propagate=False`로 잠가두는 로거들입니다."""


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

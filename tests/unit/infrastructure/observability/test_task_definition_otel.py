"""배포 정의의 OTel 환경변수 — Grafana 수신 한도(초당 500KB)를 넘지 않게 보내는 쪽입니다."""

import json
from pathlib import Path

from opentelemetry.util.http import parse_excluded_urls

_TASK_DEFINITION = Path(__file__).parents[4] / "deploy" / "ecs" / "task-definition.json"


def _environment() -> dict[str, str]:
    definition = json.loads(_TASK_DEFINITION.read_text(encoding="utf-8"))
    return {
        item["name"]: item["value"] for item in definition["containerDefinitions"][0]["environment"]
    }


def test_폴링_조회만_httpx_계측에서_빠진다() -> None:
    """**제외 정규식이 넓으면 정상 server 호출의 span 도 같이 사라집니다.**

    1초마다 도는 `transcript-cursors` 조회만 빼고 전사 조회·snapshot·apply 는 남아야 합니다.
    """
    excluded = parse_excluded_urls(_environment()["OTEL_PYTHON_HTTPX_EXCLUDED_URLS"])
    base = "http://server.internal:8080"

    assert [
        excluded.url_disabled(f"{base}/internal/v1/notes/transcript-cursors?noteId=0R1"),
        excluded.url_disabled(
            f"{base}/internal/v1/notes/0R1Q3TMN6P4QY/transcript?after=0&limit=500"
        ),
        excluded.url_disabled(f"{base}/internal/v1/notes/0R1Q3TMN6P4QY/snapshot"),
    ] == [True, False, False]


def test_OTLP_전송은_압축한다() -> None:
    """수신 한도가 바이트 기준이라 압축하지 않은 분량이 그대로 한도에 쌓입니다."""
    assert _environment()["OTEL_EXPORTER_OTLP_COMPRESSION"] == "gzip"

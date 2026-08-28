"""분석 lane 이 접수부터 heymoa-server 저장까지 가는가.

**콜백 경로와 잡 상태는 실서버에서만 갈립니다.** 우리 쪽 스텁은 202 만 보고 끝나므로,
callback 이 404 나 500 을 받아도 초록입니다 — 실제로 둘 다 밟았습니다.
"""

import time
from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"
ANALYSIS = "0K9GVJT2C4QE1"
SEGMENTS = [
    {
        "segmentId": "0K9GVJT2C4G01",
        "text": "목요일에 배포하기로 합니다",
        "startMs": 0,
        "endMs": 1500,
    },
    {
        "segmentId": "0K9GVJT2C4G02",
        "text": "QA는 수요일까지 끝냅니다",
        "startMs": 2000,
        "endMs": 3500,
    },
]


def _request(analysis_id: str) -> dict[str, object]:
    return {
        "analysisId": analysis_id,
        "noteId": NOTE,
        "callbackUrl": f"http://server:8080/internal/v1/callbacks/analyses/{analysis_id}",
        "speakerState": "NONE",
        "segments": SEGMENTS,
    }


def _wait(read: Callable[[], str], expected: str, *, seconds: int = 60) -> str:
    deadline = time.monotonic() + seconds
    seen = ""
    while time.monotonic() < deadline:
        seen = read()
        if seen == expected:
            return seen
        time.sleep(2)
    return seen


@pytest.fixture(scope="module")
def analysed(
    seeded: None,
    ai_call: Callable[..., tuple[int, list[str]]],
    server_sql: Callable[[str], str],
) -> str:
    server_sql(
        "INSERT INTO analysis_jobs (id, note_id, status, created_at, updated_at, retried_by_watchdog) "
        f"VALUES ('{ANALYSIS}','{NOTE}','RUNNING', now(), now(), false) "
        "ON CONFLICT (id) DO UPDATE SET status='RUNNING'"
    )
    status, _ = ai_call("/internal/v1/analyses", _request(ANALYSIS))
    assert status == 202
    return _wait(
        lambda: server_sql(f"SELECT status FROM analysis_jobs WHERE id='{ANALYSIS}'"), "SUCCEEDED"
    )


def test_분석이_서버_잡을_성공으로_닫습니다(analysed: str) -> None:
    assert analysed == "SUCCEEDED"


def test_회의록_항목이_서버에_남습니다(analysed: str, server_sql: Callable[[str], str]) -> None:
    assert int(server_sql("SELECT count(*) FROM meeting_items")) > 0


def test_중복_callback은_항목을_늘리지_않습니다(
    analysed: str,
    ai_call: Callable[..., tuple[int, list[str]]],
    server_sql: Callable[[str], str],
) -> None:
    """**워치독 재디스패치가 설계된 경로입니다.** 두 번째가 항목을 또 넣으면 반쪽이 남습니다."""
    before = int(server_sql("SELECT count(*) FROM meeting_items"))

    status, _ = ai_call("/internal/v1/analyses", _request(ANALYSIS))
    time.sleep(15)

    assert (status, int(server_sql("SELECT count(*) FROM meeting_items"))) == (202, before)

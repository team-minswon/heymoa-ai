"""실시간 lane 이 heymoa-server 와 끝까지 왕복하는가.

**계약 vocabulary 는 여기서만 걸립니다.** `shortlistVersion`·`channel`·`evidence` 필드를
우리가 만든 픽스처로 재면 우리가 아는 것만 검증합니다 — 넷 다 실서버에 붙여서야 드러났습니다.
"""

import time
from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"


def _wait(read: Callable[[], str], expected: str, *, seconds: int = 30) -> str:
    deadline = time.monotonic() + seconds
    seen = ""
    while time.monotonic() < deadline:
        seen = read()
        if expected in seen:
            return seen
        time.sleep(1)
    return seen


def test_확정_발화가_서버_후보로_적용됩니다(
    seeded: None, say: Callable[[str], None], server_sql: Callable[[str], str]
) -> None:
    """`APPLIED` 가 나야 채널 매핑과 evidence 모양이 전부 통과한 것입니다."""
    say("목요일에 배포하기로 합니다")

    seen = _wait(lambda: server_sql("SELECT status FROM context_classification_runs"), "APPLIED")

    assert "APPLIED" in seen


def test_적용된_run은_거절_사유가_남지_않습니다(
    seeded: None, server_sql: Callable[[str], str]
) -> None:
    """**`REJECTED_INVALID` 는 계약을 어긴 것입니다.** 하나라도 있으면 vocabulary 가 틀렸습니다."""
    assert (
        server_sql(
            "SELECT count(*) FROM context_classification_runs WHERE status='REJECTED_INVALID'"
        )
        == "0"
    )


def test_watermark가_경계까지_전진합니다(
    seeded: None, say: Callable[[str], None], ai_sql: Callable[[str], str]
) -> None:
    say("QA는 수요일까지 끝냅니다")

    seen = _wait(
        lambda: ai_sql(
            f"SELECT watermark_sequence > 0 FROM live_context_progress WHERE note_id='{NOTE}'"
        ),
        "t",
    )

    assert seen == "t"


def test_lane은_활성으로_남습니다(seeded: None, ai_sql: Callable[[str], str]) -> None:
    """차단으로 끝나면 계약이나 자격 증명이 어긋난 것입니다."""
    assert (
        ai_sql(f"SELECT lane_status FROM live_context_progress WHERE note_id='{NOTE}'") == "ACTIVE"
    )

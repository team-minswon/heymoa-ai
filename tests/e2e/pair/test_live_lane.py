"""실시간 lane 이 heymoa-server 와 끝까지 왕복하는가.

**계약 vocabulary 는 여기서만 걸립니다.** `shortlistVersion`·`channel`·`evidence` 필드를
우리가 만든 픽스처로 재면 우리가 아는 것만 검증합니다 — 넷 다 실서버에 붙여서야 드러났습니다.
"""

import time
from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"

# 서버는 run 상태를 컬럼으로 두지 않고 `completed_at`·`rejection_reason` 에서 셈합니다
# (`TranscriptAnalysisRun.status`). 그 규칙 중 이 테스트가 보는 가지만 옮긴 것입니다.
APPLIED_RUNS = (
    "SELECT CASE WHEN rejection_reason IS NOT NULL THEN 'REJECTED' "
    "WHEN completed_at IS NULL THEN 'IN_PROGRESS' ELSE 'APPLIED' END "
    "FROM transcript_analysis_runs"
)
REFERENCES_COUNT = "SELECT count(*) FROM proposal_citations WHERE role = 'REFERENCES'"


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

    seen = _wait(lambda: server_sql(APPLIED_RUNS), "APPLIED")

    assert "APPLIED" in seen


def test_적용된_run은_거절_사유가_남지_않습니다(
    seeded: None, server_sql: Callable[[str], str]
) -> None:
    """**`REJECTED_INVALID` 는 계약을 어긴 것입니다.** 하나라도 있으면 vocabulary 가 틀렸습니다."""
    assert (
        server_sql(
            "SELECT count(*) FROM transcript_analysis_runs WHERE rejection_reason IS NOT NULL"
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


def test_앞_맥락을_REFERENCES로_인용한_apply가_서버에_남습니다(
    seeded: None, say: Callable[[str], None], server_sql: Callable[[str], str]
) -> None:
    """`seeded` 의 첫 발화가 앞 맥락이 되고, 이 발화의 cycle 에서 fake 모델이 그 줄을
    `references` 로 냅니다. 서버가 배치 밖 REFERENCES 를 받는 것은 여기서만 보입니다.

    첫 발화가 자기 배치로 먼저 적용돼야 합니다. 같은 배치에 묶이면 앞 맥락이 비어
    참조할 줄이 없습니다."""
    _wait(lambda: server_sql(APPLIED_RUNS), "APPLIED")
    before = int(server_sql(REFERENCES_COUNT))
    say("그 결정은 보안팀 검토가 끝난 뒤에 적용합니다")

    seen = _wait(lambda: server_sql(f"SELECT ({REFERENCES_COUNT}) > {before}"), "t")

    assert seen == "t"


def test_lane은_활성으로_남습니다(seeded: None, ai_sql: Callable[[str], str]) -> None:
    """차단으로 끝나면 계약이나 자격 증명이 어긋난 것입니다."""
    assert (
        ai_sql(f"SELECT lane_status FROM live_context_progress WHERE note_id='{NOTE}'") == "ACTIVE"
    )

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


def _wait(read: Callable[[], str], expected: str, *, seconds: int = 90) -> str:
    """관계를 켠 게이트(시간 상한 30초)에서는 발화 뒤 배치까지 40초 남짓 걸려, 게이트보다 넉넉히 기다립니다."""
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
    """이 발화를 처리한 run 이 앞 맥락 REFERENCES 를 남기는지를 봅니다.

    개수가 아니라 귀속으로 봅니다 — 인용 → 변경 → run 을 따라가 이 발화의 sequence 를
    덮는 run 에 REFERENCES 행이 있어야 합니다. 앞 테스트가 남긴 발화와 같은 배치에 묶여도,
    이전 실행의 행이 남아 있어도 셈에 안 듭니다. 앞 발화가 제 배치로 먼저 적용돼 있어야
    이 발화에 앞 맥락이 생깁니다."""
    _wait(lambda: server_sql(APPLIED_RUNS), "APPLIED")
    text = "그 결정은 보안팀 검토가 끝난 뒤에 적용합니다"
    say(text)

    seen = _wait(lambda: server_sql(_references_in_run_covering(text)), "t")

    assert seen == "t"


def _references_in_run_covering(text: str) -> str:
    """본문이 같은 발화 중 마지막 것의 sequence 를 덮는 run 의 REFERENCES 인용입니다."""
    return (
        "SELECT count(*) > 0 FROM proposal_citations r "
        "JOIN proposal_changes c ON c.id = r.origin_change_id "
        "JOIN transcript_analysis_runs run ON run.id = c.run_id "
        "WHERE r.role = 'REFERENCES' AND "
        f"(SELECT max(sequence) FROM transcript_segments WHERE text = '{text}') "
        "BETWEEN run.start_sequence AND run.end_sequence"
    )


def test_취소_발화가_서버에서_철회로_닫힙니다(
    seeded: None, say: Callable[[str], None], server_sql: Callable[[str], str]
) -> None:
    """가짜 모델은 batch 에 "취소" 가 있으면 첫 후보를 CLOSE 합니다(RETRACTS + 앞 맥락 참조).

    보는 것은 모델의 판단이 아니라 배관입니다 — 앞 맥락을 참조한 CLOSE 가 인용 규칙에
    안 버려지고 서버 원장에서 그 명제가 CLOSED·RETRACTED 로 남는가."""
    _wait(lambda: server_sql(APPLIED_RUNS), "APPLIED")
    say("아까 그 배포 건은 취소하자")

    seen = _wait(lambda: server_sql(RETRACTED_PROPOSALS), "t")

    assert seen == "t"


RETRACTED_PROPOSALS = (
    "SELECT count(*) > 0 FROM proposals WHERE status = 'CLOSED' AND close_reason = 'RETRACTED'"
)


def test_lane은_활성으로_남습니다(seeded: None, ai_sql: Callable[[str], str]) -> None:
    """차단으로 끝나면 계약이나 자격 증명이 어긋난 것입니다."""
    assert (
        ai_sql(f"SELECT lane_status FROM live_context_progress WHERE note_id='{NOTE}'") == "ACTIVE"
    )

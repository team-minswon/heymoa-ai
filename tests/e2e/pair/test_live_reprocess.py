"""실시간 lane 이 대기 칸의 구간을 회의가 끝난 뒤에도 다시 들어 서버에 적용하는가.

가짜 모델이 실시간 분류에만 500 을 내 첫 배치를 대기 칸으로 보내고, 회의를 끝낸 뒤 모델을 되살려
운영자 명령으로 대기 칸을 당깁니다. **보는 것은 서버가 종료된 회의의 재처리 적용을 받는가입니다** —
워터마크가 이미 경계에 닿은 뒤 들어오는 run 이라, 서버가 이것을 거절하면 재처리가 서버에서 막힙니다.
그 뒤 회의 뒤 분석이 재처리한 구간까지 읽고 요청 A의 요약을 내는지도 봅니다 — 준비 판정이 대기 칸을
원본을 다시 읽으라는 실패로 끝내면 여기서 드러납니다. 화자 분리 잡이 없는 fixture이므로 관계·담당·기한을
맡는 요청 B는 이 검사 범위에 없습니다.

회의 종료를 처음 본 tick 에 lane 이 대기 칸을 한 번 당기지만 그때는 모델이 아직 실패하므로, 되살린
뒤에는 운영자 명령이 당깁니다.
"""

import json
import subprocess
from collections.abc import Callable
from typing import Any

import pytest

from tests.e2e.pair.conftest import SETTLED, flow_status, wait_until

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

PREFIX = "0K9GVJT2X4"
"""다른 짝 파일과 겹치지 않는 회의입니다. 한 세션에서 같은 노트를 다시 심으면 끝난 회의에 발화가 붙습니다."""
NOTE = f"{PREFIX}N01"

Sql = Callable[[str], str]

WAITING = (
    "SELECT count(*) FROM live_context_attempts "
    f"WHERE note_id='{NOTE}' AND status='FAILED' AND next_attempt_at IS NOT NULL"
)
COMPLETE = (
    "SELECT watermark_sequence = boundary_sequence FROM live_context_progress "
    f"WHERE note_id='{NOTE}'"
)
APPLIED_AFTER_END = (
    "SELECT count(*) > 0 FROM transcript_analysis_runs run JOIN notes n ON n.id = run.note_id "
    f"WHERE run.note_id='{NOTE}' AND run.start_sequence = 1 AND run.completed_at IS NOT NULL "
    "AND run.rejection_reason IS NULL AND run.created_at > n.meeting_ended_at"
)


@pytest.fixture(scope="module")
def pulled(
    seed: Callable[..., None],
    ai_sql: Sql,
    server_api: Callable[..., tuple[int, Any]],
    fake_model: Callable[..., dict[str, Any]],
    ai_exec: Callable[..., subprocess.CompletedProcess[str]],
) -> subprocess.CompletedProcess[str]:
    """첫 배치를 대기 칸에 두고 회의를 끝낸 뒤 대기 칸을 당깁니다. 명령의 결과를 돌려줍니다."""
    fake_model("/configure", {"FAIL_SCHEMA": "live_context"})
    try:
        seed(PREFIX, "init")
        wait_until(lambda: ai_sql(WAITING), lambda s: s == "1")
        seed(PREFIX, "meeting")
        assert server_api("POST", f"/v1/notes/{NOTE}/meeting-end")[0] == 200
        wait_until(lambda: ai_sql(COMPLETE), lambda s: s == "t")
    finally:
        fake_model("/configure", {})
    return ai_exec("python", "scripts/live_reprocess.py", "--note", NOTE)


def test_운영자_명령이_대기_칸을_당깁니다(pulled: subprocess.CompletedProcess[str]) -> None:
    assert pulled.returncode == 0, pulled.stderr


def test_회의가_끝난_뒤_다시_든_구간을_서버가_적용합니다(
    pulled: subprocess.CompletedProcess[str], server_sql: Sql
) -> None:
    seen = wait_until(lambda: server_sql(APPLIED_AFTER_END), lambda s: s == "t")

    assert seen == "t"


def test_다시_든_구간이_처리되면_대기_칸이_닫힙니다(
    pulled: subprocess.CompletedProcess[str],
    server_sql: Sql,
    ai_sql: Sql,
    ai_exec: Callable[..., subprocess.CompletedProcess[str]],
) -> None:
    """닫히지 않으면 대기 칸이 backoff 마다 같은 구간을 또 듭니다.

    처리로 덮인 대기 칸은 다음 확인 때 다시 읽지 않고 닫힙니다. 다음 확인이 backoff 뒤(짝 정책에서 120 초)라
    명령으로 한 번 더 당겨 지금 확인하게 합니다.
    """
    wait_until(lambda: server_sql(APPLIED_AFTER_END), lambda s: s == "t")
    ai_exec("python", "scripts/live_reprocess.py", "--note", NOTE)

    seen = wait_until(lambda: ai_sql(WAITING), lambda s: s == "0")

    assert seen == "0"


REQUESTED_REGIONS = (
    "SELECT jsonb_agg(request_body::jsonb->'requestedRegions') FROM meeting_analysis_requests "
    f"WHERE note_id='{NOTE}'"
)
REGIONS = (
    "SELECT string_agg(r->>'region' || '=' || (r->>'status'), ',' ORDER BY r->>'region') "
    "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
    f"WHERE q.note_id='{NOTE}' AND q.callback_body IS NOT NULL"
)


def test_재처리한_화자_분리_잡_없는_회의의_요청_A가_요약만_냅니다(
    pulled: subprocess.CompletedProcess[str],
    server_sql: Sql,
    server_api: Callable[..., tuple[int, Any]],
) -> None:
    wait_until(lambda: flow_status(server_api, NOTE), lambda s: s in SETTLED)

    # 화자 분리 잡이 없어 요청 A만 있습니다. 관계·담당·기한 요청 B는 화자 분리 뒤에만 섭니다.
    status, body = server_api("GET", f"/v1/notes/{NOTE}/analyses/flow")
    regions = {r["region"]: r["status"] for r in body["data"]["regions"]}
    assert (
        json.loads(server_sql(REQUESTED_REGIONS)),
        server_sql(REGIONS),
        status,
        body["data"]["status"],
        regions,
    ) == (
        [["SUMMARY"]],
        "SUMMARY=SUCCEEDED",
        200,
        "REVIEWABLE",
        {"SUMMARY": "SUCCEEDED", "RELATIONS": "SKIPPED", "ITEM_ENRICHMENT": "SKIPPED"},
    )

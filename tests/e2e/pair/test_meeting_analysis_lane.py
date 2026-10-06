"""회의 뒤 분석이 heymoa-server 와 끝까지 왕복하는가(qa.md Q1·Q4).

회의 종료 → 화자 분리(가짜 SUCCEEDED) → 분석 요청 → 콜백 → 검토 → 확정 → 다음 회의의 프로젝트 관계까지
한 흐름입니다. 모델 판단은 여기서 재지 않고(평가 셋의 일), 가짜 모델이 입력의 라벨·번호로 낸 답이
양쪽의 선별과 저장을 지나는지만 봅니다. 확정은 AI 를 부르지 않지만 프로젝트 지식이 바뀌어 개념 요약 요청을 엽니다. 그 요청은 큐를 거쳐 ai 가
되묻고 결과 callback 까지 오는지 봅니다(APP-786).
"""

from collections.abc import Callable
from typing import Any

import pytest

from tests.e2e.pair.conftest import wait_until

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NEXT_MEETING = "0K9GVJT2R4"
"""확정 뒤 같은 프로젝트에서 여는 다음 회의입니다."""

Sql = Callable[[str], str]
Api = Callable[..., tuple[int, Any]]


def _regions(server_sql: Sql, note: str) -> str:
    return server_sql(
        "SELECT string_agg(r->>'region' || '=' || (r->>'status'), ',' ORDER BY r->>'region') "
        "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
        f"WHERE q.note_id='{note}' AND q.callback_body IS NOT NULL"
    )


ALL_REGIONS = "ITEM_ENRICHMENT=SUCCEEDED,RELATIONS=SUCCEEDED,SUMMARY=SUCCEEDED"
"""화자 분리가 성공한 회의의 두 요청을 합친 영역입니다. 요청 B 는 화자 분리 뒤라 흐름 상태보다 늦게 올 수 있습니다."""


def _settled_regions(server_sql: Sql, note: str, expected: str) -> str:
    return wait_until(lambda: _regions(server_sql, note), lambda value: value == expected)


def _flow(server_api: Api, note: str) -> str:
    status: str = server_api("GET", f"/v1/notes/{note}/analyses/flow")[1]["data"]["status"]
    return status


@pytest.fixture(scope="module")
def next_meeting(approved: int, analyse: Callable[[str], str]) -> str:
    return analyse(NEXT_MEETING)


def test_분석한_회의에_검토가_생깁니다(analysed: str, server_sql: Sql) -> None:
    """흐름 상태로 보지 않습니다. 승인 지식 lane 이 먼저 확정하면 검토 가능이 이미 확정으로 넘어가 있습니다."""
    assert server_sql(f"SELECT count(*) FROM meeting_reviews WHERE note_id='{analysed}'") == "1"


def test_분석_요청은_큐를_거쳐_나갔습니다(analysed: str, server_sql: Sql) -> None:
    """분석 결과는 요청이 어느 길로 왔든 같아서, 큐를 거쳤다는 것은 server 아웃박스 행으로만 보입니다."""
    assert (
        server_sql(
            "SELECT string_agg(DISTINCT status, ',') FROM outbox_events "
            f"WHERE event_type='MEETING_ANALYSIS_REQUESTED' AND payload->>'noteId'='{analysed}'"
        )
        == "PUBLISHED"
    )


def test_확정이_연_프로젝트_개념_요약_요청은_큐를_거쳐_나갑니다(
    approved: int, server_sql: Sql
) -> None:
    """프로젝트 지식이 바뀌면 server 가 요청과 아웃박스 행을 같은 트랜잭션에 남기고 발행기가 큐로 보냅니다."""
    published = wait_until(
        lambda: server_sql(
            "SELECT coalesce(string_agg(DISTINCT status, ','), '') FROM outbox_events "
            "WHERE event_type='PROJECT_ANALYSIS_REQUESTED'"
        ),
        lambda value: value == "PUBLISHED",
    )
    assert (approved, published) == (200, "PUBLISHED")


def test_프로젝트_개념_요약_결과가_callback_으로_돌아옵니다(approved: int, server_sql: Sql) -> None:
    """ai 가 큐 메시지를 받아 server 에 되묻고 요약을 만든 뒤 callback 으로 보낸 것은 요청 행의 callback_body 로 보입니다."""
    answered = wait_until(
        lambda: server_sql(
            "SELECT count(*) FROM project_analysis_requests WHERE callback_body IS NOT NULL"
        ),
        lambda count: int(count) > 0,
    )
    assert (approved, int(answered) > 0) == (200, True)


def test_요청_A_의_요약_대비와_요청_B_의_담당이_모두_성공합니다(
    analysed: str, server_sql: Sql
) -> None:
    """**요약·담당이 `INVALID_OUTPUT` 이면 선별이 입력 표 밖 참조를 받은 것입니다.**"""
    assert _settled_regions(server_sql, analysed, ALL_REGIONS) == ALL_REGIONS


def test_요약은_안건_경로의_결정_종합이_낸_제목으로_나갑니다(
    analysed: str, server_sql: Sql
) -> None:
    """종합이 대체 결과로 떨어지거나 현행 경로로 돌면 영역은 성공인데 이 제목이 없습니다."""
    assert (
        server_sql(
            "SELECT count(*) FROM meeting_analysis_requests "
            f"WHERE note_id='{analysed}' AND callback_body LIKE '%짝 확인용 종합 제목%'"
        )
        == "1"
    )


def test_할_일에_담당과_기한_제안이_검토_항목에_붙습니다(analysed: str, server_api: Api) -> None:
    """담당·기한은 화자 분리 뒤의 요청 B(ITEM_ENRICHMENT)로만 오고, server 는 검토 항목의 제안으로 보입니다."""

    def suggested() -> str:
        items = server_api("GET", f"/v1/notes/{analysed}/meeting-review")[1]["data"]["items"]
        return str(
            any(
                (item["suggestedAssignment"] or {}).get("assignee") is not None
                and item["suggestedAssignment"]["due"] is not None
                for item in items
                if item["kind"] == "ACTION_ITEM"
            )
        )

    assert wait_until(suggested, lambda value: value == "True") == "True"


def test_검토를_확정하면_프로젝트_할_일이_생깁니다(approved: int, server_sql: Sql) -> None:
    assert (approved, server_sql("SELECT count(*) > 0 FROM project_tasks")) == (200, "t")


def test_다음_회의의_분석이_검토_가능에_섭니다(next_meeting: str, server_api: Api) -> None:
    assert _flow(server_api, next_meeting) == "REVIEWABLE"


def test_다음_회의가_확정된_항목과의_프로젝트_관계를_냅니다(
    next_meeting: str, server_sql: Sql
) -> None:
    """확정한 결정·할 일을 후보로 찾아 관계를 냈는지 봅니다(Q4). 0 이면 색인이나 후보가 비었습니다."""
    assert (
        server_sql(
            "SELECT sum(jsonb_array_length(r->'result'->'projectRelations')) > 0 "
            "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'RELATIONS'"
        )
        == "t"
    )


def test_다음_회의가_확정된_할_일의_담당_기한_변경을_냅니다(
    next_meeting: str, server_sql: Sql
) -> None:
    assert (
        server_sql(
            "SELECT sum(jsonb_array_length(r->'result'->'taskChanges')) > 0 "
            "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'RELATIONS'"
        )
        == "t"
    )


SPEAKERLESS = "0K9GVJT2V4"
"""화자 분리 잡이 없는 회의입니다(pyannote 꺼짐·소리 없음). 서버가 회의 종료 뒤 스스로 요청합니다."""
FAILED_DIARIZATION = "0K9GVJT2W4"
"""화자 분리가 실패한 회의입니다. 서버에 화자 분리 재실행 경로가 없어 회의 시작자가 분석을 다시 요청합니다."""


@pytest.fixture(scope="module")
def speakerless(analyse: Callable[..., str]) -> str:
    return analyse(SPEAKERLESS, diarization=None)


@pytest.fixture(scope="module")
def failed_diarization(analyse: Callable[..., str]) -> str:
    return analyse(FAILED_DIARIZATION, diarization="FAILED")


def test_화자_분리_잡이_없는_회의는_자동_요청으로_검토_가능에_섭니다(
    speakerless: str, server_api: Api
) -> None:
    assert _flow(server_api, speakerless) == "REVIEWABLE"


def test_화자_분리가_실패한_회의도_자동_요청으로_검토_가능에_섭니다(
    failed_diarization: str, server_api: Api
) -> None:
    assert _flow(server_api, failed_diarization) == "REVIEWABLE"


def test_화자_정보가_없는_회의는_담당을_요청하지_않고_요약과_대비만_냅니다(
    speakerless: str, server_sql: Sql
) -> None:
    """담당·기한(ITEM_ENRICHMENT)은 화자 분리가 성공한 뒤의 요청 B 에만 있습니다. 화자가 없으면 요청 B 가 없습니다."""
    assert _regions(server_sql, speakerless) == "RELATIONS=SUCCEEDED,SUMMARY=SUCCEEDED"


PARTIAL = "0K9GVJT2Y4"
"""실시간 분석이 항목 하나를 버린 회의입니다. 실제 모델이 흔히 내는 모양이라 run 이 부분 반영이 됩니다."""
DROPPED_UTTERANCE = "이건 흘려 들으셔도 됩니다"
"""가짜 모델의 `DROP_WORD` 입니다. 없는 줄을 근거로 든 항목이 하나 더 나와 ai 가 그것만 버립니다."""


@pytest.fixture(scope="module")
def partially_read(analyse: Callable[..., str]) -> str:
    return analyse(PARTIAL, utterance=DROPPED_UTTERANCE)


def test_항목_일부를_버린_실시간_분석이_있어도_서버가_스스로_요청하고_ai_가_받습니다(
    partially_read: str, server_api: Api, server_sql: Sql
) -> None:
    """서버의 요청 조건이 ai 의 읽힌 구간(`meeting_readiness._READ_PAIRS`)보다 좁으면 요청 행이 안 생겨
    흐름이 멈춥니다. 앞 값은 전제입니다 — 부분 반영 run 이 없으면 이 검사는 아무것도 안 본 것입니다."""
    partial = server_sql(
        "SELECT count(*) > 0 FROM transcript_analysis_runs "
        f"WHERE note_id='{partially_read}' AND completed_at IS NOT NULL "
        "AND rejection_reason IS NULL AND cardinality(drop_reasons) > 0"
    )
    regions = _settled_regions(server_sql, partially_read, ALL_REGIONS)
    assert (partial, _flow(server_api, partially_read), regions) == ("t", "REVIEWABLE", ALL_REGIONS)

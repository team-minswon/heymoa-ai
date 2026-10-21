"""회의 뒤 분석이 heymoa-server 와 끝까지 왕복하는가(qa.md Q1·Q4).

회의 종료 → 화자 분리(가짜 SUCCEEDED) → 분석 요청 → 콜백 → 검토 → 확정 → 다음 회의의 프로젝트 관계까지
한 흐름입니다. 모델 판단은 여기서 재지 않고(평가 셋의 일), 가짜 모델이 입력의 라벨·번호로 낸 답이
양쪽의 선별과 저장을 지나는지만 봅니다. 확정은 AI 를 부르지 않지만 프로젝트 지식이 바뀌어 개념 요약 요청을 엽니다. 그 요청은 큐를 거쳐 ai 가
되묻고 결과 callback 까지 오는지 봅니다(APP-786).
"""

import json
from collections.abc import Callable
from typing import Any

import pytest

from tests.e2e.pair.conftest import TASK_UTTERANCE, wait_until
from tests.e2e.pair.test_knowledge_lane import _project_turn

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
def approved_task_states(
    approved: int, analysed: str, server_sql: Sql
) -> dict[str, dict[str, Any]]:
    return _project_task_states(server_sql, analysed)


@pytest.fixture(scope="module")
def next_meeting(
    approved: int,
    analyse: Callable[[str], str],
    approved_task_states: dict[str, dict[str, Any]],
) -> str:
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


def test_요청_A_의_요약과_요청_B_의_관계_담당이_모두_성공합니다(
    analysed: str, server_sql: Sql
) -> None:
    """**요약·담당이 `INVALID_OUTPUT` 이면 선별이 입력 표 밖 참조를 받은 것입니다.**"""
    assert _settled_regions(server_sql, analysed, ALL_REGIONS) == ALL_REGIONS


def test_요약과_관계_담당은_서로_다른_요청에_배정됩니다(analysed: str, server_sql: Sql) -> None:
    assert (
        server_sql(
            "SELECT string_agg(names, '|' ORDER BY names) FROM (SELECT "
            "(SELECT string_agg(r->>'region', ',' ORDER BY r->>'region') "
            "FROM jsonb_array_elements(q.callback_body::jsonb->'regions') r) names "
            f"FROM meeting_analysis_requests q WHERE q.note_id='{analysed}' "
            "AND q.callback_body IS NOT NULL) requests"
        )
        == "ITEM_ENRICHMENT,RELATIONS|SUMMARY"
    )


def test_요약은_안건_해석_뒤_회의_정리가_낸_제목으로_나갑니다(
    analysed: str, server_sql: Sql
) -> None:
    """회의 정리가 대체 결과로 떨어지면 영역은 성공이어도 이 제목이 없습니다."""
    assert (
        server_sql(
            "SELECT count(*) FROM meeting_analysis_requests "
            f"WHERE note_id='{analysed}' AND callback_body LIKE '%짝 확인용 회의 제목%'"
        )
        == "1"
    )


def test_안건_한_줄이_server_가_받은_요약에_실립니다(analysed: str, server_sql: Sql) -> None:
    """server 가 sections[].summary 를 받았는지 봅니다(APP-1074). 모르는 칸이면 callback 전체가 거절됩니다."""
    assert (
        server_sql(
            "SELECT count(*) FROM meeting_analysis_requests "
            f"WHERE note_id='{analysed}' AND callback_body LIKE '%짝 확인용 안건 핵심%'"
        )
        == "1"
    )


def test_회의_정리가_server_가_받은_요약에_실립니다(analysed: str, server_sql: Sql) -> None:
    assert (
        server_sql(
            "SELECT count(*) FROM meeting_analysis_requests q, "
            "jsonb_array_elements(q.callback_body::jsonb->'regions') r "
            f"WHERE q.note_id='{analysed}' AND r->>'region' = 'SUMMARY' "
            "AND r->'result'->>'abstract' = '짝 확인용 회의 정리입니다.'"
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


def test_다음_회의가_승격_항목과의_강한_관계를_conflicts에_냅니다(
    next_meeting: str, server_sql: Sql
) -> None:
    """현재·이전 회의 명제의 충돌로 대신 통과하지 않도록 APPROVED 끝점까지 봅니다."""
    assert (
        server_sql(
            "SELECT count(*) > 0 FROM meeting_analysis_requests q, "
            "jsonb_array_elements(q.callback_body::jsonb->'regions') r, "
            "jsonb_array_elements(r->'result'->'conflicts') c "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'RELATIONS' "
            "AND c->'target'->>'type' = 'APPROVED' "
            "AND c->>'kind' IN ('CONFLICTS_WITH','SUPERSEDES','CANCELS','RESOLVES')"
        )
        == "t"
    )


def test_다음_회의가_승격_항목과의_이어짐을_meetingLinks로_보냅니다(
    next_meeting: str, server_sql: Sql
) -> None:
    assert (
        server_sql(
            "SELECT count(*) > 0 FROM meeting_analysis_requests q, "
            "jsonb_array_elements(q.callback_body::jsonb->'regions') r, "
            "jsonb_array_elements(r->'result'->'meetingLinks') l "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'RELATIONS' "
            "AND l->'target'->>'type' = 'APPROVED' AND l->>'kind' = 'SUCCEEDS'"
        )
        == "t"
    )


def test_새_관계의_옛_칸은_빈_목록입니다(next_meeting: str, server_sql: Sql) -> None:
    assert (
        server_sql(
            "SELECT bool_and(r->'result'->'projectRelations' = '[]'::jsonb "
            "AND r->'result'->'taskChanges' = '[]'::jsonb "
            "AND r->'result'->'agendaLinks' = '[]'::jsonb) "
            "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'RELATIONS'"
        )
        == "t"
    )


def test_다음_회의가_앞선_회의와의_안건_이어짐을_냅니다(next_meeting: str, server_sql: Sql) -> None:
    """앞선 노트(`priorNotes`)를 받아 안건 이어짐을 SUMMARY에 싣고 server가 받았는지 봅니다."""
    assert (
        server_sql(
            "SELECT sum(jsonb_array_length(r->'result'->'agendaLinks')) > 0 "
            "FROM meeting_analysis_requests q, jsonb_array_elements(q.callback_body::jsonb->'regions') r "
            f"WHERE q.note_id='{next_meeting}' AND r->>'region' = 'SUMMARY'"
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


def test_화자_정보가_없는_회의는_요청_A의_요약만_냅니다(speakerless: str, server_sql: Sql) -> None:
    """담당·기한(ITEM_ENRICHMENT)은 화자 분리가 성공한 뒤의 요청 B 에만 있습니다. 화자가 없으면 요청 B 가 없습니다."""
    assert _regions(server_sql, speakerless) == "SUMMARY=SUCCEEDED"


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


# 같은 module의 다음 회의 fixture를 재사용해 재분석·승인이 중복 실행되지 않게 합니다.
def _callback_packet(server_sql: Sql, note: str, region: str) -> dict[str, Any]:
    query = (
        "SELECT jsonb_build_object('requestId', q.id, 'inputs', q.request_body::jsonb->'inputs', "
        "'result', r->'result') FROM meeting_analysis_requests q, "
        "jsonb_array_elements(q.callback_body::jsonb->'regions') r "
        f"WHERE q.note_id='{note}' AND r->>'region'='{region}' "
        "AND r->>'status'='SUCCEEDED' ORDER BY q.created_at DESC LIMIT 1"
    )
    packet: dict[str, Any] = json.loads(wait_until(lambda: server_sql(query), bool))
    return packet


def _response_data(response: tuple[int, Any]) -> dict[str, Any]:
    status, body = response
    assert status == 200, body
    data: dict[str, Any] = body["data"]
    return data


def _summary(server_api: Api, note: str) -> dict[str, Any]:
    return _response_data(server_api("GET", f"/v1/notes/{note}/meeting-review/summary"))


def _project_links(server_api: Api, server_sql: Sql, note: str) -> dict[str, Any]:
    project = server_sql(f"SELECT project_id FROM notes WHERE id='{note}'")
    return _response_data(server_api("GET", f"/v1/projects/{project}/meeting-links?noteId={note}"))


def _stored_agendas(server_sql: Sql, note: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(
        server_sql(
            "SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY ordinal, id), '[]'::jsonb) "
            f"FROM note_agendas a WHERE note_id='{note}'"
        )
    )
    return rows


def _agenda_id(endpoint: dict[str, Any], rows: list[dict[str, Any]], request_id: str) -> str:
    matches = [
        row["id"]
        for row in rows
        if row["id"] == endpoint.get("agendaId")
        or (
            endpoint.get("ref") is not None
            and row["source_request_id"] == request_id
            and row["source_ref"] == endpoint["ref"]
        )
    ]
    assert len(matches) == 1, (endpoint, matches)
    return str(matches[0])


@pytest.mark.parametrize("note_fixture", ["analysed", "next_meeting"])
def test_public_머리말과_제목이_수신한_요약_원문과_일치합니다(
    note_fixture: str,
    request: pytest.FixtureRequest,
    server_sql: Sql,
    server_api: Api,
) -> None:
    note: str = request.getfixturevalue(note_fixture)
    raw = _callback_packet(server_sql, note, "SUMMARY")["result"]
    public = _summary(server_api, note)
    assert ([lead["text"] for lead in public["lead"]], public["headline"]["text"]) == (
        [raw["abstract"]],
        raw["headline"],
    )


@pytest.mark.parametrize("note_fixture", ["analysed", "next_meeting"])
def test_public_안건의_저장_id와_요약이_callback_섹션과_일치합니다(
    note_fixture: str,
    request: pytest.FixtureRequest,
    server_sql: Sql,
    server_api: Api,
) -> None:
    note: str = request.getfixturevalue(note_fixture)
    packet = _callback_packet(server_sql, note, "SUMMARY")
    stored = _stored_agendas(server_sql, note)
    expected = [
        (_agenda_id(section, stored, packet["requestId"]), section["title"], section["summary"])
        for section in packet["result"]["sections"]
    ]
    actual = [
        (a["agendaId"], a["title"], a["summary"]) for a in _summary(server_api, note)["agendas"]
    ]
    assert (bool(expected), actual) == (True, expected)


def _approved_link(link: dict[str, Any]) -> tuple[Any, ...]:
    return (
        link["source"]["proposalId"],
        link["source"]["revision"],
        link["target"]["type"],
        link["target"]["itemId"],
        link["target"]["revision"],
        link["kind"],
        link["reason"],
        tuple(link["evidenceSequences"]),
    )


@pytest.mark.parametrize(
    ("field", "kinds"),
    [
        ("conflicts", {"CONFLICTS_WITH", "SUPERSEDES", "CANCELS", "RESOLVES"}),
        ("meetingLinks", {"SUCCEEDS"}),
    ],
)
def test_public_승격_대상_관계가_원문의_끝점_판_사유_근거를_보존합니다(
    next_meeting: str,
    server_sql: Sql,
    server_api: Api,
    field: str,
    kinds: set[str],
) -> None:
    raw = _callback_packet(server_sql, next_meeting, "RELATIONS")["result"][field]
    expected = sorted(
        _approved_link(link) for link in raw if link["target"].get("type") == "APPROVED"
    )
    public = _project_links(server_api, server_sql, next_meeting)[field]
    actual = sorted(
        _approved_link(link)
        for link in public
        if link["source"]["noteId"] == next_meeting and link["target"].get("type") == "APPROVED"
    )
    assert (bool(expected), {row[5] for row in expected} <= kinds, actual) == (True, True, expected)


def test_public_안건_연결이_callback_ref를_저장된_양끝_id로_풉니다(
    next_meeting: str,
    server_sql: Sql,
    server_api: Api,
) -> None:
    packet = _callback_packet(server_sql, next_meeting, "SUMMARY")
    source = _stored_agendas(server_sql, next_meeting)
    expected = [
        (
            next_meeting,
            _agenda_id(link["source"], source, packet["requestId"]),
            link["target"]["noteId"],
            _agenda_id(
                link["target"],
                _stored_agendas(server_sql, link["target"]["noteId"]),
                packet["requestId"],
            ),
        )
        for link in packet["result"]["agendaLinks"]
    ]
    public = _project_links(server_api, server_sql, next_meeting)
    actual = [
        (
            link["source"]["noteId"],
            link["source"]["agendaId"],
            link["target"]["noteId"],
            link["target"]["agendaId"],
        )
        for link in public["agendaLinks"]
        if link["source"]["noteId"] == next_meeting
    ]
    known = {(note["noteId"], a["agendaId"]) for note in public["notes"] for a in note["agendas"]}
    assert (
        bool(expected),
        sorted(actual),
        all((a, b) in known and (c, d) in known for a, b, c, d in actual),
    ) == (
        True,
        sorted(expected),
        True,
    )


def _project_task_states(server_sql: Sql, note: str) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = json.loads(
        server_sql(
            "SELECT coalesce(jsonb_object_agg(id, to_jsonb(t)), '{}'::jsonb) FROM ("
            "SELECT id, revision, task_status, content, assignee_type, assignee_id, "
            "assignee_label, due_date FROM project_tasks "
            f"WHERE project_id=(SELECT project_id FROM notes WHERE id='{note}') ORDER BY id) t"
        )
    )
    return states


def test_관계_수신만으로_기존_승인_업무_상태가_바뀌지_않습니다(
    next_meeting: str,
    approved_task_states: dict[str, dict[str, Any]],
    server_sql: Sql,
) -> None:
    assert _settled_regions(server_sql, next_meeting, ALL_REGIONS) == ALL_REGIONS
    after = _project_task_states(server_sql, next_meeting)
    actual = {task: after.get(task) for task in approved_task_states}
    assert (bool(approved_task_states), actual) == (True, approved_task_states)
    assert any(task["task_status"] == "OPEN" for task in approved_task_states.values())


def test_새_요청의_이전_할_일_상태가_승인된_실제_업무와_일치합니다(
    next_meeting: str,
    analysed: str,
    server_sql: Sql,
) -> None:
    packet = _callback_packet(server_sql, next_meeting, "RELATIONS")
    actual = {
        p["reference"]["proposalId"]: p.get("taskStatus")
        for note in packet["inputs"]["priorNotes"]
        if note["noteId"] == analysed
        for p in note["proposals"]
        if p["kind"] == "ACTION_ITEM"
    }
    expected = json.loads(
        server_sql(
            "SELECT coalesce(jsonb_object_agg(i.proposal_id, t.task_status), '{}'::jsonb) "
            "FROM meeting_reviews r JOIN meeting_review_items i ON i.review_id=r.id "
            "JOIN project_tasks t ON t.id=i.task_id "
            f"WHERE r.note_id='{analysed}' AND i.included AND i.kind='ACTION_ITEM'"
        )
    )
    assert (bool(expected), actual, set(expected.values())) == (True, expected, {"OPEN"})


@pytest.fixture(scope="module")
def following_meeting(next_meeting: str, analyse: Callable[..., str], server_sql: Sql) -> str:
    assert _settled_regions(server_sql, next_meeting, ALL_REGIONS) == ALL_REGIONS
    return analyse("0K9GVJT3B4", diarization=None)


def test_후속_요청의_previous가_공개된_실제_이전_안건_연결과_일치합니다(
    following_meeting: str,
    next_meeting: str,
    server_sql: Sql,
    server_api: Api,
) -> None:
    packet = _callback_packet(server_sql, following_meeting, "SUMMARY")
    actual = [
        (a["agendaId"], a["previous"]["noteId"], a["previous"]["agendaId"])
        for note in packet["inputs"]["priorNotes"]
        if note["noteId"] == next_meeting
        for a in note["agendas"]
        if a.get("previous")
    ]
    expected = [
        (link["source"]["agendaId"], link["target"]["noteId"], link["target"]["agendaId"])
        for link in _project_links(server_api, server_sql, next_meeting)["agendaLinks"]
        if link["source"]["noteId"] == next_meeting
    ]
    assert (bool(expected), sorted(actual)) == (True, sorted(expected))


def test_internal_overview가_수신한_abstract_전문을_보존합니다(
    analysed: str,
    server_sql: Sql,
    server_internal_api: Callable[[str], tuple[int, Any]],
) -> None:
    raw = _callback_packet(server_sql, analysed, "SUMMARY")["result"]
    data = _response_data(server_internal_api(f"/internal/v1/notes/{analysed}/context"))
    assert data["analysis"]["overview"] == raw["abstract"]


@pytest.fixture(scope="module")
def untitled_meeting(seed: Callable[..., None], server_sql: Sql, server_api: Api) -> str:
    prefix = "0K9GVJT3A4"
    note = f"{prefix}N01"
    seed(prefix, "init")
    server_sql(f"UPDATE notes SET title='' WHERE id='{note}'")
    seed(prefix, "say", TASK_UTTERANCE)
    seed(prefix, "meeting")
    seed(prefix, "diarize")
    assert server_api("POST", f"/v1/notes/{note}/meeting-end")[0] == 200
    _callback_packet(server_sql, note, "SUMMARY")
    return note


def test_빈_회의_제목을_callback_헤드라인으로_채워_public에_보존합니다(
    untitled_meeting: str,
    server_sql: Sql,
    server_api: Api,
) -> None:
    raw = _callback_packet(server_sql, untitled_meeting, "SUMMARY")["result"]
    public = _response_data(server_api("GET", f"/v1/notes/{untitled_meeting}"))
    assert (bool(raw["headline"]), public["title"]) == (True, raw["headline"])


def _outgoing_pages(
    steps: list[dict[str, Any]],
    server_api: Api,
    turn_frames: Callable[[str], list[dict[str, Any]]],
    fake_model: Callable[..., dict[str, Any]],
) -> list[dict[str, Any]]:
    since = fake_model("/seen")["count"]
    fake_model("/configure", {"TOOLCALL": "1", "TOOLCALL_PLAN": json.dumps(steps)})
    try:
        frames = _project_turn(server_api, turn_frames)
        batches = fake_model(f"/seen?since={since}")["inputs"]
    finally:
        fake_model("/configure", {})
    items = [item for batch in batches if isinstance(batch, list) for item in batch]
    calls = {
        item["call_id"]
        for item in items
        if isinstance(item, dict)
        and item.get("type") == "function_call"
        and item.get("name") == "workspace_meeting_outgoing_links"
    }
    outputs = {
        item["call_id"]: json.loads(
            item["output"]
            .removeprefix('<evidence name="workspace_meeting_outgoing_links">\n')
            .removesuffix("\n</evidence>")
        )
        for item in items
        if isinstance(item, dict)
        and item.get("type") == "function_call_output"
        and item.get("call_id") in calls
    }
    assert (len(outputs), frames[-1]["event"]) == (len(steps), "message_end")
    return list(outputs.values())


@pytest.mark.parametrize("summary_only", [False, True], ids=["두원본", "요약원본만"])
def test_회의_연결_도구가_실서버의_두_원본과_페이지를_보존합니다(
    summary_only: bool,
    next_meeting: str,
    following_meeting: str,
    server_sql: Sql,
    server_api: Api,
    turn_frames: Callable[[str], list[dict[str, Any]]],
    fake_model: Callable[..., dict[str, Any]],
) -> None:
    """도구 선택은 대본이며, 분석 callback·조회 권한·다음 페이지·본문은 실제 서버 결과입니다."""
    note = following_meeting if summary_only else next_meeting
    summary = _callback_packet(server_sql, note, "SUMMARY")
    relations = None if summary_only else _callback_packet(server_sql, note, "RELATIONS")
    source = summary["result"]["agendaLinks"]
    total = len(source) + (
        len(relations["result"]["meetingLinks"]) + len(relations["result"]["conflicts"])
        if relations
        else 0
    )
    assert total > 0
    position = {
        "phase": "LINKS",
        "request_id": relations["requestId"] if relations else None,
        "summary_request_id": summary["requestId"],
    }
    args = {"project": "P1", "source_note": note, "limit": 1}
    steps = [
        {
            "name": "workspace_meeting_outgoing_links",
            "args": args | (position | {"after_link_index": index} if index else {}),
        }
        for index in range(total + 1)
    ]
    pages = _outgoing_pages(steps, server_api, turn_frames, fake_model)
    for index, page in enumerate(pages):
        assert (page["phase"], page["requestId"], page["summaryRequestId"]) == (
            "LINKS",
            position["request_id"],
            summary["requestId"],
        )
        rows = page["meetingLinks"] + page["agendaLinks"] + page["conflicts"]
        assert [row["index"] for row in rows] == ([index] if index < total else [])
        assert (page["hasMore"], page["nextLinkIndex"]) == (
            index < total - 1,
            index + 1 if index < total - 1 else None,
        )
    if relations:
        conflicts = [row["link"] for page in pages for row in page["conflicts"]]
        expected = relations["result"]["conflicts"]
        assert len(conflicts) == len(expected) > 0
        for actual, raw in zip(conflicts, expected, strict=True):
            assert {key: actual["target"][key] for key in raw["target"]} == raw["target"]
            assert {key: actual["source"][key] for key in raw["source"]} == raw["source"]
            assert (actual["kind"], actual["reason"], actual["evidenceSequences"]) == (
                raw["kind"],
                raw["reason"],
                raw["evidenceSequences"],
            )

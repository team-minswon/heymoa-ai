"""PRO-56 의 비즈니스 요구를 사용자 경로 그대로 짝에서 봅니다(보드 `39-pro-56-pair-coverage`).

**채팅은 heymoa-server 공개 API 로 몹니다.** 사용자가 대화를 만들고 메시지를 보내면 server 가 ai 를 부르고,
화면처럼 턴 스트림(SSE)에 붙어 있어야 server 가 승인 카드를 행으로 세웁니다. 승인도 server 공개 API 로 답하고,
그 뒤 ai 가 승인 id 를 들고 server 내부 쓰기 경로를 부릅니다. ai 로 직접 보내면 승인 행이 없어 쓰기 가드가
막으므로, 쓰기 왕복은 이 길로만 끝까지 봅니다.

가짜 모델이 도구 순서를 정합니다(`TOOLCALL_PLAN`). 모델이 무엇을 고를지는 이 파일의 대상이 아니고, 고른
호출이 server 와 화면 흐름을 끝까지 지나가는지가 대상입니다.
"""

import json
import re
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from tests.e2e.pair.conftest import COMPOSE, COMPOSE_FILE, MEMBER, _access_token

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

WORKSPACE = "0K9GVJT2C4W01"
PROJECT = "0K9GVJT2C4P01"
COVERED = "0K9GVJT2V1"
"""이 파일이 분석까지 돌려 검토 가능에 세우는 회의입니다. 다른 파일의 회의와 섞지 않습니다."""
OTHER_WORKSPACE = "0K9GVJT2V2W01"
OTHER_NOTE = "0K9GVJT2V2N01"
TASKS = [f"0K9GVJT2V3T0{n}" for n in range(1, 6)]
"""SQL 로 심는 할 일입니다. 수정·덮어쓰기·일괄·거절이 하나씩 씁니다."""
DUE = "2026-10-31"
RUN = new_tsid().to_string()[-5:]
"""실행마다 다른 꼬리입니다. `PAIR_KEEP=1` 로 같은 DB 에 다시 돌려도 앞 실행의 행과 섞이지 않습니다."""
CREATED = f"서버 경유 할 일 {RUN}"
NEXT_NOTE = f"다음 짝 회의 {RUN}"

SERVER_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{13}")
"""server id(TSID) 꼴입니다. 사용자에게 보이는 카드·결과 문장에는 없어야 합니다."""

Api = Callable[..., tuple[int, Any]]
Sql = Callable[[str], str]
Model = Callable[..., dict[str, Any]]
Frames = list[dict[str, Any]]

SSE = """
import json, time, urllib.request

req = urllib.request.Request(
    "http://server:8080__PATH__",
    headers={"Cookie": "access_token=__TOKEN__", "Accept": "text/event-stream"},
)
frames, current, deadline = [], {}, time.monotonic() + 150
with urllib.request.urlopen(req, timeout=150) as response:
    for raw in response:
        line = raw.decode().rstrip("\\n").rstrip("\\r")
        if not line:
            if current:
                frames.append(current)
            current = {}
        elif not line.startswith(":"):
            key, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            current[key] = json.loads(value) if key == "data" else value
        if time.monotonic() > deadline:
            break
if current:
    frames.append(current)
print(json.dumps(frames, ensure_ascii=False))
"""
"""화면이 하는 대로 턴 스트림에 붙습니다. server 가 종료 프레임(답 끝·오류·승인 카드)에서 닫습니다."""


@dataclass
class Asked:
    chat: str
    turn: str
    frames: Frames

    def card(self) -> dict[str, Any]:
        return next(f["data"] for f in self.frames if f["event"] == "tool_approval_request")


def _events(frames: Frames) -> list[str]:
    return [frame["event"] for frame in frames]


def _result(frames: Frames) -> dict[str, Any]:
    return next(f["data"] for f in frames if f["event"] == "tool_call_result")


def _sse(path: str) -> Frames:
    done = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "ai", "python", "-"],
        cwd=COMPOSE,
        input=SSE.replace("__PATH__", path).replace("__TOKEN__", _access_token(MEMBER)),
        capture_output=True,
        text=True,
        check=True,
    )
    frames: Frames = json.loads(done.stdout.splitlines()[-1])
    return frames


@pytest.fixture(scope="module")
def ask(server_api: Api) -> Callable[..., Asked]:
    """새 대화에 메시지 하나를 보내고 턴 스트림을 종료 프레임까지 읽습니다."""

    def run(message: str, *, notes: tuple[str, ...] = (), projects: tuple[str, ...] = ()) -> Asked:
        status, created = server_api(
            "POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "짝 점검"}
        )
        assert status == 201, created
        chat = created["data"]["chatId"]
        status, sent = server_api(
            "POST",
            f"/v1/agent-chats/{chat}/messages",
            {"message": message, "noteIds": list(notes), "projectIds": list(projects)},
        )
        assert status == 202, sent
        turn = sent["data"]["turnId"]
        return Asked(chat, turn, _sse(f"/v1/agent-chats/{chat}/turns/{turn}/events"))

    return run


@pytest.fixture(scope="module")
def decide(server_api: Api) -> Callable[[Asked, str], Frames]:
    """승인 카드에 답하고, 같은 턴 스트림을 카드 뒤부터 다시 읽습니다."""

    def run(asked: Asked, decision: str) -> Frames:
        card = asked.card()
        status, body = server_api(
            "POST",
            f"/v1/agent-chats/{asked.chat}/approvals/{card['approvalId']}/resolve",
            {"decision": decision},
        )
        assert status == 202, body
        after = asked.frames[-1]["id"]
        return _sse(f"/v1/agent-chats/{asked.chat}/turns/{asked.turn}/events?after={after}")

    return run


@pytest.fixture
def plan(fake_model: Model) -> Iterator[Callable[..., None]]:
    """가짜 모델이 부를 도구 순서를 정합니다. 시험이 끝나면 기본값으로 돌립니다."""

    def configure(*steps: dict[str, Any], **knobs: str) -> None:
        fake_model("/configure", {"TOOLCALL": "1", "TOOLCALL_PLAN": json.dumps(steps), **knobs})

    yield configure
    fake_model("/configure", {})


def handoff(intent: str) -> dict[str, Any]:
    return {
        "name": "handoff_heymoa",
        "args": {
            "intent": intent,
            "target": "짝 워크스페이스",
            "task": "사용자가 말한 변경",
            "expected": "바뀐 결과",
            "background": "",
        },
    }


def call(name: str, **args: Any) -> dict[str, Any]:
    return {"name": name, "args": args}


@pytest.fixture(scope="module")
def note(analyse: Callable[..., str], server_sql: Sql) -> str:
    """분석을 마친 회의 하나와, 그 워크스페이스의 할 일·다른 워크스페이스의 회의를 심습니다."""
    covered = analyse(COVERED)
    # 화자 목록은 업체가 준 구간(turn)에서 셉니다. `seed-pair.sh diarize` 는 매핑만 심어 라벨을 지정할 수 없습니다.
    server_sql(
        "INSERT INTO diarization_turns (id, diarization_job_id, note_id, speaker_label, started_at_ms, ended_at_ms, "
        "created_at, updated_at) SELECT "
        f"'{COVERED}' || 'R' || lpad(sequence::text, 2, '0'), '{COVERED}D01', note_id, speaker_label, "
        "started_at_ms, ended_at_ms, now(), now() "
        f"FROM transcript_segments WHERE note_id = '{covered}' ON CONFLICT DO NOTHING"
    )
    server_sql(
        "INSERT INTO project_tasks (id, project_id, revision, content, task_status, created_at, updated_at) "
        + "VALUES "
        + ", ".join(
            f"('{task}', '{PROJECT}', 1, '심은 할 일 {n}', 'OPEN', now(), now())"
            for n, task in enumerate(TASKS, 1)
        )
        + " ON CONFLICT DO NOTHING;"
        + f"INSERT INTO workspaces (id, name, created_at, updated_at) VALUES ('{OTHER_WORKSPACE}', '남의', now(), now()) ON CONFLICT DO NOTHING;"
        + f"INSERT INTO projects (id, workspace_id, name, created_at, updated_at) VALUES ('0K9GVJT2V2P01', '{OTHER_WORKSPACE}', '남의', now(), now()) ON CONFLICT DO NOTHING;"
        + "INSERT INTO notes (id, project_id, title, created_at, updated_at, meeting_status, audio_retained) "
        + f"VALUES ('{OTHER_NOTE}', '0K9GVJT2V2P01', '남의 회의', now(), now(), 'ENDED', false) ON CONFLICT DO NOTHING;"
    )
    return covered


def _item(server_sql: Sql, note: str) -> str:
    return server_sql(
        "SELECT i.item_id FROM meeting_review_items i JOIN meeting_reviews r ON r.id = i.review_id "
        f"WHERE r.note_id = '{note}' AND i.kind IN ('ACTION_ITEM', 'ISSUE', 'QUESTION') "
        "ORDER BY i.item_id LIMIT 1"
    )


# ── 쓰기와 승인 ──────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def created(
    note: str, fake_model: Model, ask: Callable[..., Asked], decide: Callable[[Asked, str], Frames]
) -> tuple[Asked, Frames]:
    """할 일 만들기를 승인까지 끝낸 턴입니다. 여러 시험이 같은 왕복을 다른 눈으로 봅니다."""
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    handoff("tasks"),
                    call("heymoa_create_task", project_id=PROJECT, content=CREATED),
                ]
            ),
        },
    )
    try:
        asked = ask(f"짝 프로젝트에 '{CREATED}'을 만들어 주세요", projects=(PROJECT,))
        return asked, decide(asked, "APPROVED")
    finally:
        fake_model("/configure", {})


def test_R2_할_일_생성이_승인_뒤_server_에_반영됩니다(
    created: tuple[Asked, Frames], server_sql: Sql
) -> None:
    assert server_sql(f"SELECT count(*) FROM project_tasks WHERE content = '{CREATED}'") == "1"


def test_R2_할_일_이력에_에이전트_경로가_남습니다(
    created: tuple[Asked, Frames], server_sql: Sql
) -> None:
    assert (
        server_sql(
            "SELECT r.change_source FROM project_task_revisions r JOIN project_tasks t ON t.id = r.task_id "
            f"WHERE t.content = '{CREATED}'"
        )
        == "AGENT_CHAT"
    )


def test_R10_같은_승인을_다시_답하면_server_가_거절하고_실행은_한_번입니다(
    created: tuple[Asked, Frames], server_api: Api, server_sql: Sql
) -> None:
    asked, _ = created
    approval = asked.card()["approvalId"]
    again, _ = server_api(
        "POST",
        f"/v1/agent-chats/{asked.chat}/approvals/{approval}/resolve",
        {"decision": "APPROVED"},
    )
    executed = server_sql(
        f"SELECT count(*) FROM agent_chat_approval_executions WHERE approval_id = '{approval}'"
    )
    assert (again, executed) == (404, "1")


def test_R17_쓰기_결과는_바뀐_대상을_id_없이_이름으로_말합니다(
    created: tuple[Asked, Frames],
) -> None:
    _, after = created
    summary = _result(after)["summary"]
    assert (CREATED in summary, SERVER_ID.search(summary)) == (True, None)


def test_R2_할_일_카드는_프로젝트를_id_없이_이름으로_보입니다(
    created: tuple[Asked, Frames], server_sql: Sql
) -> None:
    asked, _ = created
    shown = json.dumps(asked.card()["card"], ensure_ascii=False)
    project = server_sql(f"SELECT name FROM projects WHERE id = '{PROJECT}'")
    assert (project in shown, SERVER_ID.search(shown)) == (True, None)


def test_R15_바깥_쓰기_스위치가_꺼져도_heymoa_쓰기는_돕니다(
    created: tuple[Asked, Frames], ai_exec: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    _, after = created
    switch = ai_exec("printenv", "EXTERNAL_WRITES_ENABLED").stdout.strip()
    assert (switch in {"", "false"}, _result(after)["status"]) == (True, "success")


def test_F1_도구_호출과_승인은_이벤트_프레임으로_차례대로_섭니다(
    created: tuple[Asked, Frames],
) -> None:
    asked, after = created
    before_answer = [e for e in _events(after) if e != "token"]
    assert (_events(asked.frames), before_answer) == (
        ["message_start", "tool_call_start", "tool_approval_request"],
        ["tool_approval_resolved", "tool_call_result", "message_end"],
    )


def test_F2_답_글은_token_으로만_나가고_도구_요약이_섞이지_않습니다(
    created: tuple[Asked, Frames],
) -> None:
    asked, after = created
    answer = "".join(f["data"]["delta"] for f in after if f["event"] == "token")
    tool_text = asked.card()["summary"]
    end = next(f["data"] for f in after if f["event"] == "message_end")
    assert (answer == end["content"], tool_text in answer, "token" in _events(asked.frames)) == (
        True,
        False,
        False,
    )


SAY_ORCHESTRATOR = "할 일을 만들러 갈게요"
SAY_PROVIDER = "새 할 일을 만들게요"
NARRATED = f"진행 줄 확인 할 일 {RUN}"


@pytest.fixture(scope="module")
def narrated(
    note: str, fake_model: Model, ask: Callable[..., Asked], decide: Callable[[Asked, str], Frames]
) -> Frames:
    """진짜 모델처럼 도구 호출 앞에 한 문장을 같이 내는 턴입니다. 오케스트레이터와 provider 가 한 문장씩 냅니다."""
    steps = [
        {**handoff("tasks"), "say": SAY_ORCHESTRATOR},
        {**call("heymoa_create_task", project_id=PROJECT, content=NARRATED), "say": SAY_PROVIDER},
    ]
    fake_model("/configure", {"TOOLCALL": "1", "TOOLCALL_PLAN": json.dumps(steps)})
    try:
        asked = ask(f"'{NARRATED}'을 만들어 주세요", projects=(PROJECT,))
        return asked.frames + decide(asked, "APPROVED")
    finally:
        fake_model("/configure", {})


def test_F2_진행_문장은_본문_token_으로_나가고_생각_과정에_섞이지_않습니다(
    narrated: Frames,
) -> None:
    thinking = "".join(f["data"]["text"] for f in narrated if f["event"] == "thinking_delta")
    tokens = "".join(f["data"]["delta"] for f in narrated if f["event"] == "token")
    assert (
        SAY_ORCHESTRATOR in tokens,
        SAY_PROVIDER in tokens,
        SAY_ORCHESTRATOR in thinking,
        SAY_PROVIDER in thinking,
    ) == (True, True, False, False)


def test_F2_답은_token_으로만_나가고_이으면_답_전문입니다(narrated: Frames) -> None:
    tokens = "".join(f["data"]["delta"] for f in narrated if f["event"] == "token")
    end = next(f["data"] for f in narrated if f["event"] == "message_end")
    assert (bool(tokens), tokens == end["content"]) == (True, True)


@pytest.fixture(scope="module")
def review_update(
    note: str,
    server_sql: Sql,
    fake_model: Model,
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
) -> tuple[str, str, Asked, Frames]:
    item = _item(server_sql, note)
    before = server_sql(
        f"SELECT coalesce(due_date::text, '') FROM meeting_review_items WHERE item_id = '{item}'"
    )
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    handoff("review"),
                    call("heymoa_update_review_item", note_id=note, item_id=item, due=DUE),
                ]
            ),
        },
    )
    try:
        asked = ask("이 회의 검토 항목 기한을 10월 31일로 바꿔 주세요", notes=(note,))
        return item, before, asked, decide(asked, "APPROVED")
    finally:
        fake_model("/configure", {})


def test_R1_검토_항목_수정이_승인_뒤_server_에_반영됩니다(
    review_update: tuple[str, str, Asked, Frames], server_sql: Sql
) -> None:
    item, *_ = review_update
    assert (
        server_sql(f"SELECT due_date::text FROM meeting_review_items WHERE item_id = '{item}'")
        == DUE
    )


def test_R14_카드가_server_에서_읽은_바뀌기_전_값과_바뀐_뒤_값을_보입니다(
    review_update: tuple[str, str, Asked, Frames],
) -> None:
    _, before, asked, _ = review_update
    rows = asked.card()["card"]["fields"]
    assert {"label": "기한", "before": before or "없음", "after": DUE} in rows


def test_R1_검토_항목_카드는_회의와_항목을_id_없이_이름으로_보입니다(
    review_update: tuple[str, str, Asked, Frames], note: str, server_sql: Sql
) -> None:
    item, _, asked, _ = review_update
    shown = json.dumps(asked.card()["card"], ensure_ascii=False)
    title = server_sql(f"SELECT title FROM notes WHERE id = '{note}'")
    content = server_sql(f"SELECT content FROM meeting_review_items WHERE item_id = '{item}'")
    assert (
        title in asked.card()["card"]["target"],
        " ".join(content.split())[:20] in shown,
        SERVER_ID.search(shown),
    ) == (True, True, None)


def test_R14_카드의_바뀌기_전_값이_server_현재_값과_같아_덮어쓴_필드가_없습니다(
    review_update: tuple[str, str, Asked, Frames], server_sql: Sql
) -> None:
    """server 는 받은 `before` 를 잠금 안의 지금 값과 견줘 다르면 `overwritten` 에 싣습니다. 아무도 안 고쳤으니
    비어 있어야 카드에 보인 값이 그대로 server 에 갔다는 뜻입니다(반대 경우는 R9)."""
    _, _, asked, _ = review_update
    response = server_sql(
        "SELECT coalesce(response->'data'->'overwritten', '[]'::jsonb)::text FROM agent_chat_approval_executions "
        f"WHERE approval_id = '{asked.card()['approvalId']}'"
    )
    assert response in {"[]", "null"}


def test_R3_화자_지정이_승인_뒤_server_에_반영됩니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    participant = server_sql(f"SELECT id FROM note_participants WHERE note_id = '{note}' LIMIT 1")
    plan(
        handoff("speakers"),
        call("heymoa_assign_speaker_label", note_id=note, label="S2", participant_id=participant),
    )
    asked = ask("이름 없는 화자 S2 를 민수로 지정해 주세요", notes=(note,))
    decide(asked, "APPROVED")
    assert (
        server_sql(
            f"SELECT participant_id FROM speaker_assignments WHERE note_id = '{note}' AND speaker_label = 'S2'"
        )
        == participant
    )


def test_R4_회의_생성이_승인_뒤_server_에_반영됩니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    plan(handoff("notes"), call("heymoa_create_note", project_id=PROJECT, title=NEXT_NOTE))
    decide(ask("다음 회의를 만들어 주세요", projects=(PROJECT,)), "APPROVED")
    assert server_sql(f"SELECT count(*) FROM notes WHERE title = '{NEXT_NOTE}'") == "1"


@pytest.fixture(scope="module")
def mailed(
    note: str, fake_model: Model, ask: Callable[..., Asked], decide: Callable[[Asked, str], Frames]
) -> tuple[Asked, Frames]:
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    handoff("mail"),
                    call(
                        "heymoa_send_note_result_mail",
                        note_id=note,
                        audience="NOTE_PARTICIPANTS",
                        subject="짝 회의 결과",
                        body="결정: 목요일 배포\n할 일: 배포 체크리스트",
                    ),
                ]
            ),
        },
    )
    try:
        asked = ask("참석자에게 회의 결과를 메일로 보내 주세요", notes=(note,))
        return asked, decide(asked, "APPROVED")
    finally:
        fake_model("/configure", {})


def test_R5_회의_결과_메일이_승인_뒤_한_건_접수됩니다(
    mailed: tuple[Asked, Frames], note: str, server_sql: Sql
) -> None:
    approval = mailed[0].card()["approvalId"]
    assert (
        server_sql(
            f"SELECT count(*) FROM note_result_mails WHERE note_id = '{note}' AND subject = '짝 회의 결과'"
        )
        != "0"
        and server_sql(
            f"SELECT count(*) FROM agent_chat_approval_executions WHERE approval_id = '{approval}'"
        )
        == "1"
    )


def test_R5_메일_카드가_받는_사람과_본문_전문을_보입니다(mailed: tuple[Asked, Frames]) -> None:
    card = mailed[0].card()["card"]
    shown = json.dumps(card, ensure_ascii=False)
    assert (
        any(
            row["label"].startswith("받는 사람") and row["value"] == "민수"
            for row in card["fields"]
        ),
        card["body"]["text"].startswith("결정: 목요일 배포\n할 일: 배포 체크리스트"),
        SERVER_ID.search(shown),
    ) == (True, True, None)


@pytest.fixture(scope="module")
def rejected(
    note: str, fake_model: Model, ask: Callable[..., Asked], decide: Callable[[Asked, str], Frames]
) -> tuple[Asked, Frames]:
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    handoff("tasks"),
                    call(
                        "heymoa_update_task",
                        project_id=PROJECT,
                        task_id=TASKS[0],
                        content="거절될 내용",
                    ),
                ]
            ),
        },
    )
    try:
        asked = ask("첫 할 일 내용을 바꿔 주세요", projects=(PROJECT,))
        return asked, decide(asked, "REJECTED")
    finally:
        fake_model("/configure", {})


def test_R6_거절하면_server_값이_그대로이고_실행_기록이_없습니다(
    rejected: tuple[Asked, Frames], server_sql: Sql
) -> None:
    asked, _ = rejected
    content = server_sql(f"SELECT content FROM project_tasks WHERE id = '{TASKS[0]}'")
    executed = server_sql(
        "SELECT count(*) FROM agent_chat_approval_executions "
        f"WHERE approval_id = '{asked.card()['approvalId']}'"
    )
    assert (content, executed) == ("심은 할 일 1", "0")


def test_R7_거절_결과는_사용자용_문장이고_모델_지시문이_화면에_없습니다(
    rejected: tuple[Asked, Frames],
) -> None:
    result = _result(rejected[1])
    assert (
        result["summary"],
        "도구를 더 부르지" in json.dumps(rejected[1], ensure_ascii=False),
    ) == (
        "승인하지 않아 실행하지 않았어요",
        False,
    )


def test_R8_확정된_검토의_수정은_거절되고_이유가_모델에_닿습니다(
    approved: int,
    analysed: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
    fake_model: Model,
) -> None:
    item = _item(server_sql, analysed)
    plan(
        handoff("review"),
        call("heymoa_update_review_item", note_id=analysed, item_id=item, due=DUE),
    )
    asked = ask("확정된 회의의 검토 항목 기한을 바꿔 주세요", notes=(analysed,))
    since = fake_model("/seen")["count"]
    after = decide(asked, "APPROVED")
    seen = json.dumps(fake_model(f"/seen?since={since}"), ensure_ascii=False)
    assert (_result(after)["status"], "확정" in seen) == ("error", True)


def test_R9_승인_뒤_사람이_고친_필드는_덮어쓰고_그_사실을_알립니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    plan(
        handoff("tasks"),
        call("heymoa_update_task", project_id=PROJECT, task_id=TASKS[1], content="에이전트 값"),
    )
    asked = ask("둘째 할 일 내용을 바꿔 주세요", projects=(PROJECT,))
    server_sql(
        f"UPDATE project_tasks SET content = '사람이 고친 값', revision = revision + 1, updated_at = now() "
        f"WHERE id = '{TASKS[1]}'"
    )
    after = decide(asked, "APPROVED")
    content = server_sql(f"SELECT content FROM project_tasks WHERE id = '{TASKS[1]}'")
    assert (content, "덮어썼" in _result(after)["summary"]) == ("에이전트 값", True)


def test_R11_여러_할_일은_카드_한_장으로_한_번에_바뀝니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    items = [{"project_id": PROJECT, "task_id": task, "due": DUE} for task in TASKS[2:5]]
    plan(handoff("tasks"), call("heymoa_batch_update_tasks", items=items))
    asked = ask("남은 할 일 셋의 기한을 10월 31일로 바꿔 주세요", projects=(PROJECT,))
    decide(asked, "APPROVED")
    changed = server_sql(
        "SELECT count(*) FROM project_tasks WHERE due_date = '2026-10-31' AND id IN ("
        + ", ".join(f"'{task}'" for task in TASKS[2:5])
        + ")"
    )
    assert (_events(asked.frames).count("tool_approval_request"), changed) == (1, "3")


def test_R11_여러_검토_항목은_카드_한_장으로_한_번에_바뀌고_전부_반영으로_읽습니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    """server 의 검토 일괄 수정 응답은 항목에 status 가 없습니다(한 트랜잭션). 거절로 세면 안 됩니다."""
    found = server_sql(
        "SELECT string_agg(item_id, ',' ORDER BY item_id) FROM (SELECT i.item_id FROM meeting_review_items i "
        f"JOIN meeting_reviews r ON r.id = i.review_id WHERE r.note_id = '{note}' "
        "ORDER BY i.item_id DESC LIMIT 2) t"
    ).split(",")
    items = [{"item_id": item, "content": f"일괄로 고친 항목 {n}"} for n, item in enumerate(found)]
    plan(handoff("review"), call("heymoa_batch_update_review_items", note_id=note, items=items))
    asked = ask("이 회의 검토 항목 둘의 내용을 고쳐 주세요", notes=(note,))
    after = decide(asked, "APPROVED")
    changed = server_sql(
        "SELECT count(*) FROM meeting_review_items WHERE content LIKE '일괄로 고친 항목%' AND item_id IN ("
        + ", ".join(f"'{item}'" for item in found)
        + ")"
    )
    summary = _result(after)["summary"]
    assert (len(found), changed, "2건 중 2건 반영" in summary, "거절" in summary) == (
        2,
        "2",
        True,
        False,
    )


def test_R11_일괄_상한을_넘으면_server_가_거절하고_이유가_결과에_섭니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    items = [{"project_id": PROJECT, "content": f"넘치는 할 일 {n}"} for n in range(51)]
    plan(handoff("tasks"), call("heymoa_batch_create_tasks", items=items))
    after = decide(ask("할 일 51개를 만들어 주세요", projects=(PROJECT,)), "APPROVED")
    made = server_sql("SELECT count(*) FROM project_tasks WHERE content LIKE '넘치는 할 일%'")
    assert (_result(after)["status"], made) == ("error", "0")


def test_R12_메일_하루_한도를_넘으면_거절되고_이유가_모델에_닿습니다(
    note: str,
    mailed: tuple[Asked, Frames],
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
    fake_model: Model,
) -> None:
    server_sql(
        "INSERT INTO note_result_mails (id, note_id, workspace_id, requested_by, subject, body, created_at, updated_at) "
        + "SELECT '0K9GVJT2V4M' || lpad(n::text, 2, '0'), "
        + f"'{note}', '{WORKSPACE}', '{MEMBER}', '심은 메일', '본문', now(), now() FROM generate_series(1, 30) n "
        + "ON CONFLICT DO NOTHING"
    )
    plan(
        handoff("mail"),
        call(
            "heymoa_send_note_result_mail",
            note_id=note,
            audience="NOTE_PARTICIPANTS",
            subject="또",
            body="또 보냄",
        ),
    )
    asked = ask("회의 결과 메일을 한 번 더 보내 주세요", notes=(note,))
    since = fake_model("/seen")["count"]
    after = decide(asked, "APPROVED")
    seen = json.dumps(fake_model(f"/seen?since={since}"), ensure_ascii=False)
    assert (_result(after)["status"], "한도" in seen) == ("error", True)


def test_R13_대화_워크스페이스_밖_대상은_카드_없이_거절됩니다(
    note: str, plan: Callable[..., None], ask: Callable[..., Asked], server_sql: Sql
) -> None:
    plan(handoff("notes"), call("heymoa_update_note", note_id=OTHER_NOTE, title="넘어간 제목"))
    asked = ask("저 회의 제목을 바꿔 주세요")
    title = server_sql(f"SELECT title FROM notes WHERE id = '{OTHER_NOTE}'")
    assert (
        "tool_approval_request" in _events(asked.frames),
        _result(asked.frames)["status"],
        title,
    ) == (
        False,
        "error",
        "남의 회의",
    )


# ── 상황과 구조 ──────────────────────────────────────────────────────────────


def test_S1_회의_중과_검토_가능에서_안내는_다르고_도구_목록은_같습니다(
    note: str,
    fake_model: Model,
    ai_call: Callable[..., tuple[int, list[str]]],
    turn_frames: Callable[[str], Frames],
) -> None:
    def orchestrator(meeting: str, flow: str) -> dict[str, Any]:
        since = fake_model("/seen")["count"]
        turn = new_tsid().to_string()
        ai_call(
            f"/internal/v1/agent-chats/{new_tsid().to_string()}/messages",
            {
                "message": "이 회의 어떻게 돼 가요?",
                "workspaceId": WORKSPACE,
                "requestedBy": "민수",
                "requestedByUserId": MEMBER,
                "turnId": turn,
                "noteIds": [note],
                "noteStates": [
                    {"noteId": note, "meetingStatus": meeting, "analysisFlowStatus": flow}
                ],
            },
        )
        turn_frames(turn)
        first: dict[str, Any] = fake_model(f"/seen?since={since}")["first_tool_request"]
        return {"tools": first["tools"], "input": json.dumps(first["input"], ensure_ascii=False)}

    live = orchestrator("IN_PROGRESS", "NOT_STARTED")
    review = orchestrator("ENDED", "REVIEWABLE")
    assert (
        live["tools"] == review["tools"],
        "진행 중이거나 일시정지된 회의" in live["input"],
        "검토할 수 있는 회의" in review["input"],
        "검토할 수 있는 회의" in live["input"],
    ) == (True, True, True, False)


def test_S2_승인_대기_중_노트_상태가_바뀌어도_재개한_턴이_끝납니다(
    note: str,
    plan: Callable[..., None],
    ask: Callable[..., Asked],
    decide: Callable[[Asked, str], Frames],
    server_sql: Sql,
) -> None:
    plan(handoff("notes"), call("heymoa_create_agenda", note_id=note, content="상태 바뀐 뒤 안건"))
    asked = ask("이 회의에 안건을 더해 주세요", notes=(note,))
    server_sql(
        f"UPDATE notes SET meeting_status = 'IN_PROGRESS', updated_at = now() WHERE id = '{note}'"
    )
    try:
        after = decide(asked, "APPROVED")
    finally:
        server_sql(
            f"UPDATE notes SET meeting_status = 'ENDED', updated_at = now() WHERE id = '{note}'"
        )
    assert _events(after)[-1] == "message_end"


def test_S3_할_일_질문은_workspace_탐색이_server_할_일_검색으로_답합니다(
    note: str, plan: Callable[..., None], ask: Callable[..., Asked], fake_model: Model
) -> None:
    plan(
        call("workspace_explore", question="담당 없는 할 일", goal="담당 없는 할 일 목록"),
        call("workspace_search_tasks", assignee="none"),
    )
    since = fake_model("/seen")["count"]
    asked = ask("담당 없는 할 일 알려 줘")
    seen = json.dumps(fake_model(f"/seen?since={since}"), ensure_ascii=False)
    assert ("심은 할 일" in seen, _events(asked.frames)[-1]) == (True, "message_end")


def test_S4_정리_현황_질문은_server_정리_현황을_읽습니다(
    note: str, plan: Callable[..., None], ask: Callable[..., Asked]
) -> None:
    plan(
        call("workspace_explore", question="이름 없는 화자 수", goal="정리 남은 것"),
        call("workspace_note_tidy_status", note=note),
    )
    asked = ask("이 회의 정리 얼마나 남았어?", notes=(note,))
    cards = [
        (f["data"]["tool"], _result(asked.frames)["status"])
        for f in asked.frames
        if f["event"] == "tool_call_start"
    ]
    assert (cards, _events(asked.frames)[-1]) == (
        [("workspace.note_tidy_status", "success")],
        "message_end",
    )


# ── 웹 검색 ──────────────────────────────────────────────────────────────────


def _web_turn(server_api: Api, turn_frames: Callable[[str], Frames], message: str) -> Frames:
    """server 로 새 대화에 메시지 하나를 보내고, 그 턴의 프레임을 ai 스트림에서 그대로 읽습니다.

    웹 검색어 검사가 server 에서 멤버·손님 이름을 읽어서, server 가 모르는 턴으로는 검색어를 보내지 않습니다.
    """
    status, created = server_api(
        "POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "짝 점검"}
    )
    assert status == 201, created
    chat = created["data"]["chatId"]
    status, sent = server_api(
        "POST",
        f"/v1/agent-chats/{chat}/messages",
        {"message": message, "noteIds": [], "projectIds": []},
    )
    assert status == 202, sent
    return turn_frames(sent["data"]["turnId"])


def _web_calls(fake_model: Model) -> int:
    return int(fake_model("/seen")["web_calls"])


def test_W2_사용자가_웹을_요청하면_바로_찾아_출처를_돌려줍니다(
    seeded: None,
    plan: Callable[..., None],
    server_api: Api,
    turn_frames: Callable[[str], Frames],
) -> None:
    plan(call("web_search", query="LangGraph 최신 버전", reason="user_request"))
    result = _result_frame(_web_turn(server_api, turn_frames, "웹에서 LangGraph 최신 버전 찾아 줘"))
    assert (result["status"], "1건" in result["summary"]) == ("success", True)


def test_W3_회의_탐색_없이_회의에_없음으로_부르면_문이_닫혀_게이트웨이를_안_부릅니다(
    seeded: None,
    plan: Callable[..., None],
    fake_model: Model,
    server_api: Api,
    turn_frames: Callable[[str], Frames],
) -> None:
    plan(call("web_search", query="LangGraph 최신 버전", reason="not_in_meetings"))
    before = _web_calls(fake_model)
    result = _result_frame(_web_turn(server_api, turn_frames, "LangGraph 버전 뭐였지?"))
    assert (result["status"], _web_calls(fake_model) - before) == ("error", 0)


def test_W4_한_턴에_웹_검색은_한_번입니다(
    seeded: None,
    plan: Callable[..., None],
    fake_model: Model,
    server_api: Api,
    turn_frames: Callable[[str], Frames],
) -> None:
    plan(
        call("web_search", query="LangGraph 최신 버전", reason="user_request"),
        call("web_search", query="LangChain 최신 버전", reason="user_request"),
    )
    before = _web_calls(fake_model)
    frames = _web_turn(server_api, turn_frames, "웹에서 LangGraph 랑 LangChain 버전 찾아 줘")
    statuses = [f["status"] for f in frames if f["event"] == "tool_call_result"]
    assert (statuses, _web_calls(fake_model) - before) == (["success", "error"], 1)


def test_W5_웹_검색_카드는_검색어와_건수를_보입니다(
    seeded: None,
    plan: Callable[..., None],
    server_api: Api,
    turn_frames: Callable[[str], Frames],
) -> None:
    plan(call("web_search", query="LangGraph 최신 버전", reason="user_request"))
    frames = _web_turn(server_api, turn_frames, "웹에서 LangGraph 최신 버전 찾아 줘")
    start = next(f for f in frames if f["event"] == "tool_call_start")
    assert (
        start["summary"],
        _result_frame(frames)["summary"].startswith("웹 검색 · 「LangGraph 최신 버전」"),
    ) == (
        "웹 검색 · 「LangGraph 최신 버전」",
        True,
    )


def _result_frame(frames: Frames) -> dict[str, Any]:
    return next(f for f in frames if f["event"] == "tool_call_result")


# ── 화면 흐름 ────────────────────────────────────────────────────────────────

ANSWER = (
    "회의에서 목요일에 배포하기로 정했어요. 배포 체크리스트는 민수님이 맡기로 했고 아직 끝나지 않았어요. "
    "검토 화면에는 담당이 빈 할 일이 하나 남아 있고, 이름 없는 화자도 한 명 있어요. "
    "다음 회의 전에 체크리스트를 마치고 화자를 지정하면 검토를 확정할 수 있어요. "
    "필요하면 남은 할 일의 담당을 정하는 것도 도와드릴게요."
)
"""오케스트레이터가 앞머리(`limits.rendering.plan_hold_chars`)를 붙잡았다 흘리므로 그보다 충분히 깁니다."""


def test_F3_긴_답은_여러_token_조각으로_흐르고_이으면_원문입니다(
    seeded: None,
    fake_model: Model,
    server_api: Api,
    turn_frames: Callable[[str], Frames],
) -> None:
    fake_model("/configure", {"ANSWER_TEXT": ANSWER, "ANSWER_CHUNKS": "6"})
    try:
        frames = _web_turn(server_api, turn_frames, "이 회의에서 정한 것 알려 줘")
    finally:
        fake_model("/configure", {})
    tokens = [f["delta"] for f in frames if f["event"] == "token"]
    assert (len(tokens) > 1, "".join(tokens)) == (True, ANSWER)

"""승인 지식 lane 이 두 레포를 실제로 왕복하는가 — 조회 주체 `requestedByUserId` 와 관계 확장 조회.

APP-565 가 남긴 두 경로입니다. 채팅 접수의 `requestedByUserId` 는 서버 지식 조회의 `requestedBy`
(워크스페이스 멤버 검사)가 되고, 그래프 도구는 APP-568 관계 확장 조회(`/knowledge/relations`)를
승인 판 고정으로 읽습니다. **둘 다 우리 스텁으로는 못 봅니다** — 멤버십 거절, 승인 판 불일치, 질의
파라미터의 배열 형식은 서버만 냅니다. 서버 상한은 프로파일 `project-knowledge.traversal` 입니다.

승인 항목·관계는 회의 뒤 분석을 확정해서 만듭니다(`approved`). 서버 원장에 손으로 심던 표는 V46 에서
사라졌고, 확정 흐름이 만드는 모양을 그대로 읽어야 원장이 바뀌어도 이 검사가 따라갑니다.
"""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.infrastructure.policies.loading import load_policies

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

WORKSPACE = "0K9GVJT2C4W01"
PROJECT = "0K9GVJT2C4P01"
USER = "0K9GVJT2C4B01"
STRANGER = "0K9GVJT2C4B02"
"""워크스페이스 멤버가 아닌 사용자입니다. 서버가 거절해야 합니다."""
DECISION = "목요일에 배포한다"
"""확정한 결정입니다. 항목 id 순이라 할 일보다 먼저 와서 K1 이 됩니다."""

REASON_LABEL = load_policies().relations.rule("SUPPORTS").label
"""할 일 → 결정 실행 관계의 표시 이름입니다. 승인 관계에는 AI 가 보낸 이름이 그대로 저장됩니다."""

Call = Callable[..., tuple[int, list[str]]]
Frames = Callable[[str], list[dict[str, Any]]]
FakeModel = Callable[..., dict[str, Any]]


@pytest.fixture(scope="module")
def knowledge_seeded(approved: int, server_sql: Callable[[str], str]) -> None:
    """확정이 만든 결정·할 일과 그 실행 관계에 더해, 멤버가 아닌 사용자 하나를 심습니다."""
    server_sql(
        f"""
        INSERT INTO users (id, name, email, created_at, updated_at)
          VALUES ('{STRANGER}', '외부인', 'pair-stranger@example.com', now(), now())
          ON CONFLICT DO NOTHING;
        """
    )


def _turn(
    ai_call: Call, turn_frames: Frames, requested_by_user_id: str
) -> tuple[int, list[dict[str, Any]]]:
    """프로젝트 범위의 턴 하나입니다. 범위가 프로젝트면 턴 시작에 승인 목록을 서버에서 읽습니다."""
    chat_id, turn_id = new_tsid().to_string(), new_tsid().to_string()
    status, _ = ai_call(
        f"/internal/v1/agent-chats/{chat_id}/messages",
        {
            "message": "이 프로젝트에서 정해진 것의 배경을 알려 주세요",
            "workspaceId": WORKSPACE,
            "projectIds": [PROJECT],
            "requestedBy": "민수",
            "requestedByUserId": requested_by_user_id,
            "turnId": turn_id,
        },
    )
    return status, turn_frames(turn_id)


def _context(fake_model: FakeModel) -> str:
    """가짜 모델이 마지막으로 본 입력 전체입니다. 턴 시작에 실린 승인 목록이 여기 있습니다."""
    return json.dumps(fake_model("/seen")["last"]["input"], ensure_ascii=False)


def _project_turn(
    server_api: Callable[..., tuple[int, Any]], turn_frames: Frames
) -> list[dict[str, Any]]:
    status, created = server_api(
        "POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "지식 관계 왕복"}
    )
    assert status == 201, created
    status, sent = server_api(
        "POST",
        f"/v1/agent-chats/{created['data']['chatId']}/messages",
        {
            "message": "이 프로젝트에서 정해진 것의 배경을 알려 주세요",
            "noteIds": [],
            "projectIds": [PROJECT],
        },
    )
    assert status == 202, sent
    return turn_frames(sent["data"]["turnId"])


def test_프로젝트_범위_턴은_승인_항목을_조회_주체로_읽어_싣습니다(
    knowledge_seeded: None, ai_call: Call, turn_frames: Frames, fake_model: FakeModel
) -> None:
    """**서버가 돌려준 승인 항목이어야 합니다.** 번호표 K1 이 붙어 도구가 되짚을 수 있어야 합니다."""
    status, frames = _turn(ai_call, turn_frames, USER)

    assert (status, frames[-1]["event"], f"[K1] [DECISION] {DECISION}" in _context(fake_model)) == (
        202,
        "message_end",
        True,
    )


def test_멤버가_아닌_조회_주체는_서버가_거절하고_턴은_죽지_않습니다(
    knowledge_seeded: None, ai_call: Call, turn_frames: Frames, fake_model: FakeModel
) -> None:
    """거절은 빈 목록이 아니라 '읽지 못했다' 로 실려야 모델이 없는 것과 가릅니다."""
    _, frames = _turn(ai_call, turn_frames, STRANGER)

    assert (frames[-1]["event"], "읽지 못했습니다: ACCESS_DENIED" in _context(fake_model)) == (
        "message_end",
        True,
    )


@pytest.fixture
def graph_tool(fake_model: FakeModel) -> Iterator[None]:
    """가짜 모델이 승인 지식 탐색을 맡기고, 탐색 agent 가 K1 에서 관계 조회(`workspace_knowledge_relations`)을 부르게 합니다. 끝나면 컨테이너 환경변수 값으로 돌립니다.

    `TOOLCALL` 도 같이 켭니다 — 앞선 모듈이 다른 환경으로 짝을 다시 띄우면 컨테이너는 도구 호출이
    꺼진 채 남고(`TOOLCALL=0`), 그러면 이 검사가 도구를 한 번도 안 부르고 빨갛게 됩니다.
    """
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    {"name": "knowledge_explore", "args": {"question": "K1 의 실행", "goal": ""}},
                    {
                        "name": "workspace_knowledge_relations",
                        "args": {"project": "P1", "items": ["K1"], "hops": 1},
                    },
                    {"name": "report_findings", "args": None},
                ]
            ),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def test_관계_확장_조회가_서버의_승인_관계와_끝점을_돌려줍니다(
    knowledge_seeded: None,
    graph_tool: None,
    server_api: Callable[..., tuple[int, Any]],
    turn_frames: Frames,
    fake_model: FakeModel,
) -> None:
    """K1 을 택하게 한 이유는 관계 확장 조회로 도구 결과에 들어옵니다.

    관계는 인사이트 → 결정(SUPPORTS, 회의 중 관계 thread 의 「결정의 이유」)이라 K1 로 들어오는 관계입니다.
    한 단계 확장은 들어오고 나가는 관계를 함께 따라가므로 그 인사이트가 들어옵니다.

    도구 본문은 프레임이 아니라 탐색 agent 의 다음 모델 입력(`function_call_output`)에 실리므로 가짜
    모델이 이 턴에 본 입력 전체에서 확인합니다.
    """
    since = fake_model("/seen")["count"]
    frames = _project_turn(server_api, turn_frames)
    output = json.dumps(fake_model(f"/seen?since={since}")["inputs"], ensure_ascii=False)

    events = [frame["event"] for frame in frames]

    # 위임은 단계 줄로 서지 않고 탐색 안의 도구 호출만 섭니다(APP-848). 그 하나가 시작·결과 짝을 이룹니다.
    assert (
        events.count("tool_call_start") == events.count("tool_call_result") == 1,
        REASON_LABEL in output and "목요일에는 사용자 접속이 가장 적다" in output,
    ) == (True, True)

"""승인 지식 lane 이 두 레포를 실제로 왕복하는가 — 조회 주체 `requestedByUserId` 와 관계 확장 조회.

APP-565 가 남긴 두 경로입니다. 채팅 접수의 `requestedByUserId` 는 서버 지식 조회의 `requestedBy`
(워크스페이스 멤버 검사)가 되고, 그래프 도구는 APP-568 관계 확장 조회(`/knowledge/relations`)를
승인 판 고정으로 읽습니다. **둘 다 우리 스텁으로는 못 봅니다** — 멤버십 거절, 승인 판 불일치, 질의
파라미터의 배열 형식은 서버만 냅니다. 서버 상한은 프로파일 `project-knowledge.traversal` 입니다.

승인 항목·관계는 서버 원장에 직접 심습니다. 승인 흐름(회의 검토 → 승인)은 서버의 일이고 여기서
보는 것은 읽기 왕복뿐입니다.
"""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

WORKSPACE = "0K9GVJT2C4W01"
PROJECT = "0K9GVJT2C4P01"
NOTE = "0K9GVJT2C4N01"
USER = "0K9GVJT2C4B01"
STRANGER = "0K9GVJT2C4B02"
"""워크스페이스 멤버가 아닌 사용자입니다. 서버가 거절해야 합니다."""
APPROVAL = "0K9GVJT2C4A01"
DECISION = "0K9GVJT2C4K01"
ISSUE = "0K9GVJT2C4K02"
RELATION = "0K9GVJT2C4R01"

Call = Callable[..., tuple[int, list[str]]]
Frames = Callable[[str], list[dict[str, Any]]]
FakeModel = Callable[..., dict[str, Any]]


@pytest.fixture(scope="module")
def knowledge_seeded(seeded: None, server_sql: Callable[[str], str]) -> None:
    """멤버 하나, 승인 판 1 의 결정·이슈와 그 배경 관계를 심습니다."""
    server_sql(
        f"""
        INSERT INTO users (id, name, email, created_at, updated_at)
          VALUES ('{USER}', '민수', 'pair-member@example.com', now(), now()),
                 ('{STRANGER}', '외부인', 'pair-stranger@example.com', now(), now())
          ON CONFLICT DO NOTHING;
        INSERT INTO workspace_members (id, workspace_id, user_id, role, created_at, updated_at)
          VALUES ('0K9GVJT2C4M01', '{WORKSPACE}', '{USER}', 'MEMBER', now(), now())
          ON CONFLICT DO NOTHING;
        UPDATE projects SET approval_version = 1 WHERE id = '{PROJECT}';
        INSERT INTO meeting_approvals
          (id, project_id, note_id, approved_by, request_body, approval_version, created_at, updated_at)
          VALUES ('{APPROVAL}', '{PROJECT}', '{NOTE}', '{USER}', '{{}}', 1, now(), now())
          ON CONFLICT DO NOTHING;
        INSERT INTO approved_knowledge_items
          (id, project_id, revision, kind, content, current, created_at, updated_at)
          VALUES ('{DECISION}', '{PROJECT}', 1, 'DECISION', '짝 결정: 목요일에 배포한다', true, now(), now()),
                 ('{ISSUE}', '{PROJECT}', 1, 'ISSUE', '짝 이슈: QA 인력이 부족하다', true, now(), now())
          ON CONFLICT DO NOTHING;
        INSERT INTO approved_knowledge_relations
          (id, project_id, approval_id, source_item_id, source_revision, target_item_id, target_revision,
           kind, label, definition_version, reason, conditions, current, created_at, updated_at)
          VALUES ('{RELATION}', '{PROJECT}', '{APPROVAL}', '{ISSUE}', 1, '{DECISION}', 1,
                  'BACKGROUND', '짝 배경', 1, 'QA 인력 부족이 배포 시점 결정의 배경입니다', NULL, true, now(), now())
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


def test_프로젝트_범위_턴은_승인_항목을_조회_주체로_읽어_싣습니다(
    knowledge_seeded: None, ai_call: Call, turn_frames: Frames, fake_model: FakeModel
) -> None:
    """**서버가 돌려준 승인 항목이어야 합니다.** 번호표 K1 이 붙어 도구가 되짚을 수 있어야 합니다."""
    status, frames = _turn(ai_call, turn_frames, USER)

    assert (status, frames[-1]["event"], "[K1] [DECISION] 짝 결정" in _context(fake_model)) == (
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
    """가짜 모델이 K1 에서 한 단계 관계 확장을 부르게 합니다. 끝나면 컨테이너 환경변수 값으로 돌립니다.

    `TOOLCALL` 도 같이 켭니다 — 앞선 모듈이 다른 환경으로 짝을 다시 띄우면 컨테이너는 도구 호출이
    꺼진 채 남고(`TOOLCALL=0`), 그러면 이 검사가 도구를 한 번도 안 부르고 빨갛게 됩니다.
    """
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_NAME": "project_knowledge_graph",
            "TOOLCALL_ARGS": json.dumps({"start": ["K1"], "depth": 1}),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def test_관계_확장_조회가_서버의_승인_관계와_끝점을_돌려줍니다(
    knowledge_seeded: None,
    graph_tool: None,
    ai_call: Call,
    turn_frames: Frames,
    fake_model: FakeModel,
) -> None:
    """K1 의 배경인 이슈는 목록에 실린 적이 없어 **관계 확장 조회로만** 도구 결과에 들어옵니다.

    도구 본문은 프레임이 아니라 다음 모델 입력(`function_call_output`)에 실리므로 가짜 모델이 본
    입력에서 확인합니다.
    """
    _, frames = _turn(ai_call, turn_frames, USER)
    output = _context(fake_model)

    assert (
        [frame["event"] for frame in frames][:3],
        "짝 배경" in output and "짝 이슈: QA 인력이 부족하다" in output,
    ) == (["message_start", "tool_call_start", "tool_call_result"], True)

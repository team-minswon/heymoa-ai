"""채팅 요청의 wire 포맷.

**`202` 전이라 400을 낼 수 있는 마지막 자리입니다.** 여기서 안 막으면 근거 없는
답이 스트림으로 나가고 server 로그에는 정상 턴으로 남습니다.

`toolCredentials`는 이 모델이 마지막으로 문자열로 보는 자리입니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.presentation.schemas.chat import AgentChatMessageRequest, ResolveToolApprovalRequest

CHAT_ID = "0K9GVJT2C4Q2A"
WORKSPACE_ID = "01JWORKSPACE1"
NOTE_ID = "01JKLMNOPQRST"

TOKEN = "lin_api_not-a-secret"  # noqa: S105 — 테스트용 자리표시자입니다


def _request(**overrides: object) -> AgentChatMessageRequest:
    return AgentChatMessageRequest.model_validate(
        {
            "message": "지난주 배포 얘기 정리해 줘",
            "workspaceId": WORKSPACE_ID,
            "turnId": "0K9TURN000001",
            **overrides,
        }
    )


def test_계약_표기로_받는다() -> None:
    """server가 보내는 것은 camelCase입니다. 필드 이름으로만 받으면 전부 거절됩니다."""
    assert _request().workspace_id == WORKSPACE_ID


def test_빈_메시지는_거절한다() -> None:
    """물어본 것이 없는데 모델을 부르면 답이 아무 근거 없이 나옵니다."""
    with pytest.raises(ValidationError):
        _request(message="")


def test_workspace_id가_없으면_거절한다() -> None:
    """**계약은 optional로 두지만 우리는 없으면 못 돕니다.**

    경계 판정(`WorkspaceNotes.allows`)이 이 값으로 이뤄집니다. 비면 남의 노트를 막을
    근거가 없어서, 열어두는 대신 거절합니다.
    """
    with pytest.raises(ValidationError, match="workspaceId"):
        _request(workspaceId="")


def test_계약에_없는_필드는_거절한다() -> None:
    """`extra="forbid"`가 없으면 오타 난 필드가 조용히 무시되고 기본값으로 돕니다."""
    with pytest.raises(ValidationError):
        _request(unknownField="값")


def test_범위_상한을_넘기면_거절한다() -> None:
    """판정은 `ChatTurn`이 갖습니다. 두 곳에 두면 갈라집니다."""
    with pytest.raises(ValidationError):
        _request(noteIds=[f"0NOTE{index:08d}" for index in range(21)])


def test_턴으로_옮길_때_값이_안_새어_나간다() -> None:
    request = _request(noteIds=[NOTE_ID], projectIds=[], requestedBy="민수")

    turn = request.to_turn(CHAT_ID)

    assert (turn.chat_id, turn.note_ids, turn.project_ids, turn.requested_by) == (
        CHAT_ID,
        (NOTE_ID,),
        (),
        "민수",
    )


def test_사용자_id_가_표시_이름과_나란히_턴으로_실린다() -> None:
    """지식 조회의 조회 주체는 표시 이름이 아니라 사용자 id 입니다. 서버가 안 보내면 빈 값입니다."""
    turn = _request(requestedBy="민수", requestedByUserId="0HZX2K7M9Q4AC").to_turn(CHAT_ID)

    assert (turn.requested_by, turn.requested_by_user_id) == ("민수", "0HZX2K7M9Q4AC")


def test_턴_id가_턴으로_실린다() -> None:
    """로그와 trace를 server의 턴 행에 잇는 열쇠입니다. 여기서 안 실으면 계측이 대화로만 압니다."""
    assert _request(turnId="0K9TURN000001").to_turn(CHAT_ID).turn_id == "0K9TURN000001"


def test_턴_id가_비면_거절한다() -> None:
    """스트림 키를 못 만듭니다. 형식은 안 봅니다 — 비었는지만 봅니다."""
    with pytest.raises(ValidationError):
        _request(turnId="")


def test_자격증명은_값이_아니라_이름만_드러낸다() -> None:
    """**로그에 한 번 찍히면 회수할 방법이 없습니다.**"""
    credentials = _request(toolCredentials={"linear": TOKEN}).credentials()

    assert TOKEN not in repr(credentials)


def test_자격증명은_꺼내면_원문이다() -> None:
    credentials = _request(toolCredentials={"linear": TOKEN}).credentials()

    assert credentials.values["linear"] == TOKEN


def test_승인_결정은_계약의_값만_받는다() -> None:
    """모르는 값을 통과시키면 승인인지 거절인지 모른 채 도구를 실행하게 됩니다."""
    with pytest.raises(ValidationError):
        ResolveToolApprovalRequest.model_validate({"decision": "MAYBE"})


def _state(note_id: str = NOTE_ID, meeting: str = "IN_PROGRESS") -> dict[str, str]:
    return {"noteId": note_id, "meetingStatus": meeting, "analysisFlowStatus": "DIARIZING"}


def test_노트_상태가_없으면_빈_채로_턴을_만든다() -> None:
    """옛 server 는 이 필드를 안 보냅니다. 그때 profile 은 범위만으로 고릅니다."""
    assert _request(noteIds=[NOTE_ID]).to_turn(CHAT_ID).note_states == ()


def test_모르는_상태_값도_받는다() -> None:
    """server 가 값을 더해도 턴을 거절하지 않습니다. 판정은 쓰는 쪽이 아는 값만 봅니다."""
    turn = _request(noteIds=[NOTE_ID], noteStates=[_state(meeting="ARCHIVED")]).to_turn(CHAT_ID)
    assert turn.note_states[0].meeting_status == "ARCHIVED"


def test_범위_밖_노트의_상태는_버린다() -> None:
    """상태 때문에 질문까지 거절하지 않습니다."""
    turn = _request(noteIds=[NOTE_ID], noteStates=[_state(note_id="01JOTHERNOTE1")]).to_turn(
        CHAT_ID
    )
    assert turn.note_states == ()


def test_시작_시각의_오프셋을_그대로_싣는다() -> None:
    """server 가 정한 시간대로 보여 줍니다. 여기서 환산하지 않습니다."""
    turn = _request(requestedAt="2026-10-06T20:30:00+09:00").to_turn(CHAT_ID)
    assert (
        turn.requested_at is not None
        and turn.requested_at.isoformat() == "2026-10-06T20:30:00+09:00"
    )


def test_오프셋_없는_시작_시각은_거절한다() -> None:
    """오프셋이 없으면 「오늘」을 어느 시간대로 읽을지 모릅니다."""
    with pytest.raises(ValidationError):
        _request(requestedAt="2026-10-06T20:30:00")


def test_재개_요청도_노트_상태를_받는다() -> None:
    request = ResolveToolApprovalRequest.model_validate(
        {
            "decision": "APPROVED",
            "message": "만들어 줘",
            "workspaceId": WORKSPACE_ID,
            "turnId": "0K9TURN000001",
            "noteIds": [NOTE_ID],
            "noteStates": [_state()],
        }
    )
    assert len(request.to_turn(CHAT_ID).note_states) == 1


def test_같은_노트의_상태가_두_번_오면_처음_것만_싣는다() -> None:
    """같은 회의가 두 상태로 상황 블록에 서면 모델이 어느 쪽을 믿을지 모릅니다."""
    states = [_state(meeting="IN_PROGRESS"), _state(meeting="ENDED")]
    turn = _request(noteIds=[NOTE_ID], noteStates=states).to_turn(CHAT_ID)

    assert [each.meeting_status for each in turn.note_states] == ["IN_PROGRESS"]

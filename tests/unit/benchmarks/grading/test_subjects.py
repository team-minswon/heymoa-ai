from benchmarks.chat.cases import load_cases
from benchmarks.chat.subjects import chat_subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import segment_id_of
from benchmarks.live.subjects import live_subjects
from benchmarks.meeting.subjects import analysis_subjects
from tests.paths import DATASETS

SESSION = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions[0]
CASE = load_cases(DATASETS / "samples" / "chatbot-golden-11")["note-refuses-absent"]


def _analysis_row() -> dict[str, object]:
    evidence = [segment_id_of(SESSION.session_id, 2).to_string()]
    return {
        "case_id": SESSION.session_id,
        "sections": {
            "decisions": [{"content": "배포는 금요일에 한다", "evidence": evidence}],
            "overview": [{"content": "배포 일정을 정했다", "evidence": []}],
        },
    }


def test_회의_분석은_항목마다_판정_단위가_하나다() -> None:
    assert len(analysis_subjects(_analysis_row(), SESSION)) == 2


def test_근거_세그먼트를_전사_줄_번호로_보여_준다() -> None:
    assert "근거 줄: [2]" in analysis_subjects(_analysis_row(), SESSION)[0].output


def test_근거가_없는_항목은_없음으로_보여_준다() -> None:
    assert "근거 줄: 없음" in analysis_subjects(_analysis_row(), SESSION)[1].output


def test_채팅은_턴마다_판정_단위가_하나다() -> None:
    turns = [{"answer": "기록에 없습니다", "contexts": ["근거"], "tools": []} for _ in CASE.turns]
    assert len(chat_subjects({"turns": turns}, CASE)) == len(CASE.turns)


def test_채팅_판정_단위는_부른_도구의_인자를_보여_준다() -> None:
    turns = [
        {
            "answer": "답",
            "contexts": [],
            "tools": ["notes.read"],
            "tool_args": {"notes.read": [{"q": "결제"}]},
        }
        for _ in CASE.turns
    ]
    assert '"결제"' in chat_subjects({"turns": turns}, CASE)[0].output


def test_실시간은_분류된_배치마다_판정_단위가_하나다() -> None:
    batches = [
        {"from": 1, "to": 2, "changes": [], "drops": 0, "raw_delta_count": 0},
        {"from": 3, "to": 4, "error": "터짐"},
    ]
    assert len(live_subjects({"batches": batches}, SESSION, context_lines=8)) == 1

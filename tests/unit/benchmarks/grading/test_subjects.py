from benchmarks.chat.cases import load_cases
from benchmarks.chat.subjects import chat_subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.datasets.restore import segment_id_of
from benchmarks.datasets.translation.leaves import has_hangul
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.live.subjects import live_subjects
from benchmarks.meeting.subjects import analysis_subjects
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS

SESSION = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions[0]
CASES = load_cases(DATASETS / "samples" / "chatbot-golden-11")
CASE = CASES["note-refuses-absent"]
MULTI_TURN = CASES["note-multiturn-coref"]
CHAT_KO = load_judge_text(Language.KO).chat_subject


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
    assert len(chat_subjects({"turns": turns}, CASE, text=CHAT_KO)) == len(CASE.turns)


def _tool_turns() -> dict[str, object]:
    turn = {
        "answer": "답",
        "contexts": [],
        "tools": ["notes.read"],
        "tool_args": {"notes.read": [{"q": "결제"}]},
    }
    return {"turns": [turn for _ in CASE.turns]}


def test_채팅_판정_단위는_부른_도구의_인자를_맥락에_보여_준다() -> None:
    assert '"결제"' in chat_subjects(_tool_turns(), CASE, text=CHAT_KO)[0].context


def test_채팅_판정할_산출에는_부른_도구가_없다() -> None:
    assert '"결제"' not in chat_subjects(_tool_turns(), CASE, text=CHAT_KO)[0].output


def test_채팅_판정_단위는_앞_턴의_답을_맥락에_싣는다() -> None:
    turns = [
        {"answer": f"{index}번째 답입니다", "contexts": [], "tools": []}
        for index in range(len(MULTI_TURN.turns))
    ]
    assert "0번째 답입니다" in chat_subjects({"turns": turns}, MULTI_TURN, text=CHAT_KO)[1].context


def test_승인_대기로_끝난_턴은_산출에_그_사실을_적는다() -> None:
    turns = [
        {"answer": "", "contexts": [], "tools": [], "approval_pending": "linear.create_issue"}
        for _ in CASE.turns
    ]
    assert "linear.create_issue" in chat_subjects({"turns": turns}, CASE, text=CHAT_KO)[0].output


def test_실시간은_분류된_배치마다_판정_단위가_하나다() -> None:
    batches = [
        {"from": 1, "to": 2, "changes": [], "drops": 0, "raw_delta_count": 0},
        {"from": 3, "to": 4, "error": "터짐"},
    ]
    assert (
        len(
            live_subjects(
                {"batches": batches},
                SESSION,
                context_lines=8,
                text=load_judge_text(Language.KO).live_subject,
            )
        )
        == 1
    )


def test_영어_실시간_판정_입력에는_한글이_섞이지_않는다() -> None:
    """화자 미상·앞 발화 없음·변경 없음·버린 출력 문구가 판정자의 언어를 따릅니다."""
    session = TranscriptSession.model_validate(
        {
            "session_id": "ES2002a",
            "dataset": "ami",
            "meeting_type": "scenario",
            "speaker_state": "NONE",
            "participants": [],
            "utterances": [
                {"sequence": n, "speaker": None, "text": "We ship Friday.", "finalized_after_ms": n}
                for n in (1, 2)
            ],
        }
    )
    change = {"operation": "CREATE", "kind": "DECISION", "content": "Ship Friday", "citations": []}
    batches = [
        {"from": 1, "to": 1, "changes": [], "drops": 1, "raw_delta_count": 0},
        {"from": 2, "to": 2, "changes": [change], "drops": 0, "raw_delta_count": 1},
    ]
    subjects = live_subjects(
        {"batches": batches},
        session,
        context_lines=8,
        text=load_judge_text(Language.EN).live_subject,
    )

    assert not has_hangul("".join(s.context + s.output for s in subjects))


def test_영어_채팅_판정_단위는_한글_머리를_싣지_않는다() -> None:
    turns = [{"answer": "Done.", "contexts": [], "tools": [], "tool_args": {}}]
    subject = chat_subjects({"turns": turns}, CASE, text=load_judge_text(Language.EN).chat_subject)[
        0
    ]
    assert not has_hangul(subject.context)


def test_채팅_판정_단위는_앞에_흘린_진행_줄을_빼고_답만_싣는다() -> None:
    turns = [
        {
            "answer": "회의록을 찾아볼게요.\n\n배포는 금요일입니다.",
            "cited_answer": "배포는 금요일입니다.[N1]",
            "contexts": [],
            "tools": [],
            "tool_args": {},
        }
    ]
    output = chat_subjects({"turns": turns}, CASE, text=CHAT_KO)[0].output

    assert output.endswith("답: 배포는 금요일입니다.")


def test_진행_줄이_없는_채팅_답은_흘린_답_그대로_싣는다() -> None:
    answer = "배포는 금요일입니다.\n"
    turns = [
        {
            "answer": answer,
            "cited_answer": "배포는 금요일입니다.[N1]",
            "contexts": [],
            "tools": [],
            "tool_args": {},
        }
    ]
    output = chat_subjects({"turns": turns}, CASE, text=CHAT_KO)[0].output

    assert output == f"질문: {CASE.turns[0].user}\n답: {answer}"

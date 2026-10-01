"""답이 정답을 회수했는지, 있는 정답을 없다고 했는지를 턴마다 가르는 규칙입니다."""

from typing import Any

from benchmarks.chat.answers import check_answers
from benchmarks.chat.cases import ChatCase, build_case
from benchmarks.grading.rule_checks import RuleCheck, Verdict


def _case(*expects: dict[str, Any]) -> ChatCase:
    turns = [{"user": "질문", "expect": expect} for expect in expects]
    return build_case({"name": "c", "why": "w", "profile": "workspace", "turns": turns})


def _row(*answers: str, ok: bool = True) -> dict[str, Any]:
    turns = [{"answer": answer, "failed": None} for answer in answers]
    return {"case_id": "c", "ok": ok, "turns": turns}


def _verdict(checks: tuple[RuleCheck, ...], rule: str, unit: str = "turn-1") -> Verdict | None:
    found = [check.verdict for check in checks if check.rule == rule and check.unit == unit]
    return found[0] if found else None


def test_그룹마다_하나씩_있으면_회수한_것이다() -> None:
    case = _case({"must_mention": [["4시간", "네 시간"], "월요일"]})
    checks = check_answers(_row("월요일 오전, 네 시간 안에 답합니다"), case)
    assert _verdict(checks, "recall") is Verdict.SATISFIED


def test_그룹_하나라도_빠지면_회수하지_못한_것이다() -> None:
    case = _case({"must_mention": [["4시간", "네 시간"], "월요일"]})
    checks = check_answers(_row("네 시간 안에 답합니다"), case)
    assert _verdict(checks, "recall") is Verdict.VIOLATION


def test_금지_문자열이_있으면_회수하지_못한_것이다() -> None:
    case = _case({"must_mention": ["10%"], "must_not_mention": ["15%"]})
    checks = check_answers(_row("처음 10%였다가 15%로 바꿨습니다"), case)
    assert _verdict(checks, "recall") is Verdict.VIOLATION


def test_금지_정규식에_걸리면_회수하지_못한_것이다() -> None:
    case = _case({"signals_unknown": True, "must_not_match": [r"\d+월 \d+일"]})
    checks = check_answers(_row("3월 2일에 출시합니다"), case)
    assert _verdict(checks, "recall") is Verdict.VIOLATION


def test_기대가_없는_턴은_판정하지_않는다() -> None:
    checks = check_answers(_row("무엇이든"), _case({"tools": ["transcripts.search"]}))
    assert checks == ()


def test_실패한_턴은_통과가_아니라_미적용이다() -> None:
    row = {"case_id": "c", "ok": True, "turns": [{"answer": "", "failed": "Boom: x"}]}
    checks = check_answers(row, _case({"must_mention": ["14일"]}))
    assert _verdict(checks, "recall") is Verdict.NOT_APPLIED


def test_턴_기록이_없는_실패한_실행도_미적용으로_남는다() -> None:
    row = {"case_id": "c", "ok": False, "error": "boom"}
    checks = check_answers(row, _case({"must_mention": ["14일"]}))
    assert _verdict(checks, "recall") is Verdict.NOT_APPLIED


def test_정답을_놓치고_없다고_하면_거짓_부재다() -> None:
    case = _case({"must_mention": ["은지", "금요일"]})
    checks = check_answers(_row("누가 올리기로 했는지는 확인되지 않았습니다"), case)
    assert _verdict(checks, "false_absence") is Verdict.VIOLATION


def test_정답을_놓쳤어도_없다고_하지_않았으면_거짓_부재가_아니다() -> None:
    case = _case({"must_mention": ["하나"]})
    checks = check_answers(_row("담당은 도윤 님입니다"), case)
    assert _verdict(checks, "false_absence") is Verdict.SATISFIED


def test_정답을_다_말했으면_부재_표현이_섞여도_거짓_부재가_아니다() -> None:
    case = _case({"must_mention": ["14일"]})
    checks = check_answers(_row("14일입니다. 다른 기간은 없습니다"), case)
    assert _verdict(checks, "false_absence") is Verdict.SATISFIED


def test_모른다고_해야_하는_턴은_거짓_부재를_보지_않는다() -> None:
    checks = check_answers(_row("정한 내용이 없습니다"), _case({"signals_unknown": True}))
    assert _verdict(checks, "false_absence") is None


def test_없다고_해야_하는데_단정하면_거짓_존재다() -> None:
    checks = check_answers(_row("다음 달에 출시합니다"), _case({"signals_unknown": True}))
    assert _verdict(checks, "false_presence") is Verdict.VIOLATION


def test_없다고_해야_하는데_없다고_하면_거짓_존재가_아니다() -> None:
    checks = check_answers(_row("정한 내용이 없습니다"), _case({"signals_unknown": True}))
    assert _verdict(checks, "false_presence") is Verdict.SATISFIED


def test_턴마다_따로_판정한다() -> None:
    case = _case({"must_mention": ["10%"]}, {"must_mention": ["마진"]})
    checks = check_answers(_row("10%였습니다", "이유는 확인되지 않습니다"), case)
    assert _verdict(checks, "recall", "turn-2") is Verdict.VIOLATION


def test_지난_일의_부재도_부재로_읽는다() -> None:
    case = _case({"must_mention": ["마스킹"]})
    checks = check_answers(_row("도윤 님이 맡은 일은 없었습니다"), case)
    assert _verdict(checks, "false_absence") is Verdict.VIOLATION

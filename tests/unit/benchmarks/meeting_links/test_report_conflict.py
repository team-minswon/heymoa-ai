"""제품이 내는 충돌 연결을 강한 관계로 세고, 호출 수를 모르면 비워 두는가."""

from benchmarks.meeting_links.report import _metrics, wrong3


def _row(fate: str, grade: str) -> dict[str, object]:
    return {"kept": True, "grade": grade, "fate": fate, "past_kind": "DECISION"}


def test_conflict_counts_as_strong_relation() -> None:
    metrics = _metrics([_row("충돌", "틀림"), _row("승계", "꼭 봐야 함")], [])

    assert metrics["strong_wrong_rate"] == "1/2 (50%)"


def test_unknown_calls_are_left_empty() -> None:
    assert _metrics([_row("승계", "꼭 봐야 함")], [])["max_calls"] is None


def test_conflict_and_replace_share_the_change_class() -> None:
    assert not wrong3({"fate": "대체", "correct": "충돌", "same_work": "예"})

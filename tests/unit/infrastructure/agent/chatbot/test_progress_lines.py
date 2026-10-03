"""모델 문장이 없는 두 시점의 고정 진행 줄이 위임 묶음마다 한 번씩, 맞는 때에 나가나(APP-848)."""

from typing import Any

from heymoa.application.policies.chat import ProgressLines
from heymoa.infrastructure.agent.chatbot.stream.progress_lines import ProgressMoments

LINES = ProgressLines(reporting="정리", answering="답")


def _todo(id: str, status: str) -> Any:
    return {
        "id": id,
        "goal": id,
        "worker": "meetings",
        "notes": [],
        "depends_on": [],
        "status": status,
        "finding": "",
    }


def test_위임_하나는_정리_줄과_답_줄을_한_번씩_낸다() -> None:
    moments = ProgressMoments(LINES)
    moments.record_delegations(["d1"])

    said = [moments.reporting_line(), moments.reporting_line(), moments.answering_line_after("d1")]

    assert said == ["정리", None, "답"]


def test_함께_돈_위임_넷은_마지막이_돌아올_때만_답_줄을_낸다() -> None:
    moments = ProgressMoments(LINES)
    moments.record_delegations(["d1", "d2", "d3", "d4"])

    said = [moments.answering_line_after(each) for each in ("d1", "d2", "d3", "d4")]

    assert said == [None, None, None, "답"]


def test_보고_없이_끝난_위임도_답_줄을_낸다() -> None:
    """보고를 못 썼어도 오케스트레이터는 답으로 넘어갑니다."""
    moments = ProgressMoments(LINES)
    moments.record_delegations(["d1"])

    assert moments.answering_line_after("d1") == "답"


def test_맡긴_적_없는_결과에는_답_줄을_내지_않는다() -> None:
    """검색·읽기 도구의 결과도 같은 자리로 옵니다. 그때마다 「답」이 서면 안 됩니다."""
    assert ProgressMoments(LINES).answering_line_after("search-1") is None


def test_다음_왕복의_위임은_정리_줄을_다시_낸다() -> None:
    moments = ProgressMoments(LINES)
    moments.record_delegations(["d1"])
    moments.reporting_line()
    moments.answering_line_after("d1")
    moments.record_delegations(["d2"])

    assert moments.reporting_line() == "정리"


def test_할_일이_모두_풀리면_답_줄을_한_번_낸다() -> None:
    moments = ProgressMoments(LINES)

    said = [
        moments.answering_line_for_plan([_todo("t1", "pending"), _todo("t2", "pending")]),
        moments.answering_line_for_plan([_todo("t1", "done"), _todo("t2", "pending")]),
        moments.answering_line_for_plan([_todo("t1", "done"), _todo("t2", "done")]),
        moments.answering_line_for_plan([_todo("t1", "done"), _todo("t2", "done")]),
    ]

    assert said == [None, None, "답", None]


def test_문구가_없으면_아무_줄도_내지_않는다() -> None:
    moments = ProgressMoments()
    moments.record_delegations(["d1"])

    assert (moments.reporting_line(), moments.answering_line_after("d1")) == (None, None)

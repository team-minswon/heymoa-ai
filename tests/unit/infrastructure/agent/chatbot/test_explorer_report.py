"""탐색 agent 의 보고를 항목 단위로 읽는가. 틀린 항목은 그 항목만 버리고 턴은 잇습니다."""

from typing import Any

import pytest

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.explorers.report import (
    REPORT_TOOL,
    parse_report,
    render_report,
    report_tool,
)

NOTE = "0NOTEA0000001"


def _references() -> ChatReferences:
    references = ChatReferences()
    references.notes.label_of(NOTE)
    return references


def _finding(**fields: Any) -> dict[str, Any]:
    return {
        "target": "transcript",
        "certainty": "confirmed",
        "fact": "제출은 11월 17일입니다",
        "refs": ["N1"],
        "meeting": "N1 출시 회의",
        "when": "41:20",
        "previous": "11월 3일",
        "chain": "",
    } | fields


def _parse(*findings: dict[str, Any], **extra: Any) -> Any:
    args = {"findings": list(findings), "searched": "N1 전사", "missing": [], "exhausted": False}
    return parse_report(args | extra, _references())


def test_근거_번호가_있는_발견을_받는다() -> None:
    assert len(_parse(_finding()).findings) == 1


def test_근거_번호가_없는_발견은_버린다() -> None:
    assert _parse(_finding(refs=[])).dropped == 1


def test_워크스페이스_상태_발견은_번호_없이도_받는다() -> None:
    """할 일·멤버는 번호표에 없습니다. 그 발견만 번호 없이 받습니다."""
    assert len(_parse(_finding(target="workspace", refs=[])).findings) == 1


def test_이_대화에_없는_번호만_단_발견은_버린다() -> None:
    """번호표에 없는 번호는 오케스트레이터 답에서 표식이 되지 못합니다."""
    assert _parse(_finding(refs=["N9"])).findings == ()


def test_없는_번호는_떼고_있는_번호는_남긴다() -> None:
    assert _parse(_finding(refs=["[N1]", "N9"])).findings[0].refs == ["N1"]


def test_모양이_틀린_항목은_그_항목만_버린다() -> None:
    parsed = _parse(_finding(), _finding(certainty="maybe"))

    assert (len(parsed.findings), parsed.dropped) == (1, 1)


def test_발견_목록이_없어도_터지지_않는다() -> None:
    assert parse_report({"findings": "없음"}, _references()).findings == ()


def test_발견_줄에_표식과_어느_회의와_이전_값을_단다() -> None:
    text = render_report("회의 탐색", _parse(_finding()))

    assert "제출은 11월 17일입니다[N1] (N1 출시 회의 · 41:20) · 이전 값: 11월 3일" in text


def test_못_찾은_하위_질문을_싣는다() -> None:
    text = render_report("회의 탐색", _parse(_finding(), missing=["담당자"]))

    assert "못 찾은 것:\n- 담당자" in text


def test_정상_조회에서_못_찾은_보고는_확인_범위를_한정한다() -> None:
    text = render_report(
        "회의 탐색", _parse(_finding(certainty="not_found", fact="제출일을 찾지 못했습니다"))
    )

    assert "[확인 범위에서 못 찾음·전사] 제출일을 찾지 못했습니다[N1]" in text


def test_발견_없는_실패_보고는_실패_범위를_전달한다() -> None:
    text = render_report(
        "회의 탐색",
        _parse(searched="N1 전사 검색 시도", missing=["제출일: 검색 서버 실패"], exhausted=True),
    )

    assert (
        "- (근거가 붙은 발견이 없습니다)\n못 찾은 것:\n- 제출일: 검색 서버 실패" in text
        and "확인 범위에서 못 찾음·전사" not in text
    )


@pytest.mark.parametrize(("exhausted", "judgment"), [(True, "예"), (False, "아니요")])
def test_이번_범위의_경로_소진_판단을_보고한다(exhausted: bool, judgment: str) -> None:
    text = render_report("회의 탐색", _parse(_finding(), exhausted=exhausted))

    assert (
        f"추가 경로 소진 판단: {judgment} "
        "(이번 탐색 범위의 판단이며, 전체 자료의 부재나 추가 조회 의무를 뜻하지 않습니다)"
    ) in text


@pytest.mark.parametrize(("exhausted", "judgment"), [(True, "예"), (False, "아니요")])
def test_근거가_모두_버려져도_종료_판단과_미확인_질문을_남긴다(
    exhausted: bool, judgment: str
) -> None:
    text = render_report(
        "회의 탐색", _parse(_finding(refs=["N9"]), missing=["담당자"], exhausted=exhausted)
    )

    assert text.splitlines() == [
        "# 회의 탐색 결과",
        "찾아본 범위: N1 전사",
        f"추가 경로 소진 판단: {judgment} "
        "(이번 탐색 범위의 판단이며, 전체 자료의 부재나 추가 조회 의무를 뜻하지 않습니다)",
        "- (근거가 붙은 발견이 없습니다)",
        "못 찾은 것:",
        "- 담당자",
        "(근거 번호가 없거나 틀려 버린 발견 1개)",
    ]


def test_버린_발견이_있으면_그_수를_밝힌다() -> None:
    text = render_report("회의 탐색", _parse(_finding(refs=[])))

    assert "버린 발견 1개" in text


def test_보고_도구는_strict_스키마다() -> None:
    tool = report_tool()

    assert (tool["function"]["name"], tool["function"]["strict"]) == (REPORT_TOOL, True)


def test_보고_도구의_칸은_전부_필수다() -> None:
    """strict 스키마는 선택 칸을 받지 않습니다. 하나라도 빠지면 provider 가 400 입니다."""
    item = report_tool()["function"]["parameters"]["properties"]["findings"]["items"]

    assert set(item["required"]) == set(item["properties"])


def test_사실이_비면_근거_번호가_있어도_버린다() -> None:
    assert _parse(_finding(fact="  ")).dropped == 1


def test_소문자_번호도_번호표의_번호로_맞춘다() -> None:
    assert _parse(_finding(refs=["n1"])).findings[0].refs == ["N1"]


def test_객체가_아닌_항목은_그_항목만_버린다() -> None:
    parsed = _parse("제출은 11월 17일", _finding())  # type: ignore[arg-type]

    assert (len(parsed.findings), parsed.dropped) == (1, 1)


def test_발견_줄에_결론에_닿은_경로를_단다() -> None:
    """오케스트레이터가 「어떻게 확인했나」를 답의 근거 설명에 옮길 수 있게 합니다."""
    text = render_report("회의 탐색", _parse(_finding(chain="D3 2판 → 41:20 발언으로 확인")))

    assert "· 경로: D3 2판 → 41:20 발언으로 확인" in text


def test_경로가_비면_경로를_달지_않는다() -> None:
    assert " · 경로:" not in render_report("회의 탐색", _parse(_finding()))

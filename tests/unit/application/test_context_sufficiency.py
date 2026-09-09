from heymoa.application.services.context_sufficiency import coverage, question_terms


def test_질문_낱말은_두_글자_이상만_센다() -> None:
    assert question_terms("그 결제 API 는 언제") == ("결제", "API", "언제")


def test_조사가_붙은_낱말도_근거에_있는_것으로_친다() -> None:
    assert coverage("리팩터링 얘기가", "리팩터링 얘기 나왔음") == 1.0


def test_낱말이_하나도_없는_질문은_충분으로_본다() -> None:
    assert coverage("왜?", "") == 1.0


def test_근거에_없는_낱말_비율만큼_낮아진다() -> None:
    assert coverage("배포 일정 롤백", "배포는 금요일") == 1 / 3

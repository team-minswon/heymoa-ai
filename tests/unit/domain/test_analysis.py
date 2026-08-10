from heymoa.domain.entities.analysis import MAX_EVIDENCE, MeetingItem


def test_근거가_넘치면_자른다() -> None:
    """모델이 넷 이상을 대는 답이 나옵니다. 그대로 내보내면 우리가 발행한
    `maxItems: 3`을 우리가 어깁니다."""
    item = MeetingItem(content="결제 실패율이 올랐다", evidence=("a", "b", "c", "d"))

    assert item.evidence == ("a", "b", "c")


def test_상한까지는_그대로_둔다() -> None:
    item = MeetingItem(content="결제 실패율이 올랐다", evidence=("a", "b", "c"))

    assert len(item.evidence) == MAX_EVIDENCE

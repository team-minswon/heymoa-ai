"""항목 정의와 프롬프트 조립. 형식 규칙은 스키마가 갖고 지시문은 판단 기준만 갖는다."""

from heymoa_ai.domain.entities.analysis import ActionItem, Insight
from heymoa_ai.infrastructure.analysis.sections import (
    SECTIONS,
    ActionItemsOut,
    InsightsOut,
)
from heymoa_ai.infrastructure.llm import CachedPrompt


def test_전사가_앞이고_지시가_뒤다() -> None:
    prompt = CachedPrompt(prefix="전사 본문", instruction="요약하라")

    text = prompt.render()

    assert text.index("전사 본문") < text.index("요약하라")


def test_지시가_달라도_접두는_같다() -> None:
    """접두가 갈리면 OpenAI 캐시가 한 번도 안 먹는다."""
    a = CachedPrompt(prefix="전사 본문", instruction="요약").render()
    b = CachedPrompt(prefix="전사 본문", instruction="할 일").render()

    boundary = a.index("요약")
    assert a[:boundary] == b[:boundary]


def test_항목_키는_서로_겹치지_않는다() -> None:
    keys = [s.key for s in SECTIONS]

    assert len(keys) == len(set(keys))


def test_개요만_자유_텍스트고_나머지는_스키마를_갖는다() -> None:
    by_key = {s.key: s for s in SECTIONS}

    assert by_key["overview"].schema is None
    assert by_key["action_items"].schema is ActionItemsOut
    assert by_key["insights"].schema is InsightsOut


def test_지시문에_형식_규칙이_없다() -> None:
    """markdown 기호를 지시문에 적으면 스키마와 규칙이 두 곳으로 갈린다."""
    for section in SECTIONS:
        assert "markdown" not in section.instruction.lower()
        assert "- " not in section.instruction


def test_구조화_출력이_도메인_타입으로_바뀐다() -> None:
    out = ActionItemsOut.model_validate(
        {"items": [{"content": "배포 스크립트 수정", "assignee": "민수"}, {"content": "문서 갱신"}]}
    )

    items = out.to_domain()

    assert items == (
        ActionItem(content="배포 스크립트 수정", assignee="민수"),
        ActionItem(content="문서 갱신", assignee=None),
    )


def test_빈_목록도_그대로_넘어간다() -> None:
    assert InsightsOut().to_domain() == ()
    assert InsightsOut.model_validate({"items": [{"content": "느리다"}]}).to_domain() == (
        Insight(content="느리다"),
    )
